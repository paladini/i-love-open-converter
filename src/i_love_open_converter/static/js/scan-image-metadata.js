(() => {
  const HEADER_LIMIT = 1024 * 1024;
  const TIFF_FIELD_LIMIT = 64 * 1024;

  function ascii(bytes, offset, length) {
    return String.fromCharCode(...bytes.subarray(offset, offset + length));
  }

  function viewOf(bytes) {
    return new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  }

  function dimensions(width, height, orientation = 1) {
    if (
      !Number.isSafeInteger(width)
      || !Number.isSafeInteger(height)
      || width < 1
      || height < 1
    ) return null;
    return [5, 6, 7, 8].includes(orientation)
      ? { width: height, height: width }
      : { width, height };
  }

  function readTiffFields(bytes, start = 0) {
    if (start < 0 || start + 8 > bytes.length) return null;
    const view = viewOf(bytes);
    const byteOrder = ascii(bytes, start, 2);
    if (byteOrder !== 'II' && byteOrder !== 'MM') return null;
    const littleEndian = byteOrder === 'II';
    if (view.getUint16(start + 2, littleEndian) !== 42) return null;
    const ifdOffset = start + view.getUint32(start + 4, littleEndian);
    if (ifdOffset + 2 > bytes.length) return null;
    const entryCount = view.getUint16(ifdOffset, littleEndian);
    if (entryCount > 4096 || ifdOffset + 2 + entryCount * 12 > bytes.length) return null;

    const fields = {};
    for (let index = 0; index < entryCount; index += 1) {
      const entry = ifdOffset + 2 + index * 12;
      const tag = view.getUint16(entry, littleEndian);
      if (tag !== 256 && tag !== 257 && tag !== 274) continue;
      const type = view.getUint16(entry + 2, littleEndian);
      const count = view.getUint32(entry + 4, littleEndian);
      if (count < 1 || (type !== 3 && type !== 4)) continue;
      const valueOffset = count === 1 ? entry + 8 : start + view.getUint32(entry + 8, littleEndian);
      const valueBytes = type === 3 ? 2 : 4;
      if (valueOffset + valueBytes > bytes.length) continue;
      fields[tag] = type === 3
        ? view.getUint16(valueOffset, littleEndian)
        : view.getUint32(valueOffset, littleEndian);
    }
    return fields;
  }

  async function readAt(file, prefix, offset, length) {
    if (offset < 0 || length < 0 || offset + length > file.size) return null;
    if (offset + length <= prefix.length) return prefix.subarray(offset, offset + length);
    return new Uint8Array(await file.slice(offset, offset + length).arrayBuffer());
  }

  async function readPng(file, prefix) {
    let offset = 8;
    let width;
    let height;
    let orientation = 1;
    for (let count = 0; count < 64 && offset + 8 <= file.size; count += 1) {
      const chunkHeader = await readAt(file, prefix, offset, 8);
      if (!chunkHeader) return null;
      const headerView = viewOf(chunkHeader);
      const length = headerView.getUint32(0);
      const kind = ascii(chunkHeader, 4, 4);
      const dataOffset = offset + 8;
      if (dataOffset + length + 4 > file.size) return null;
      if (kind === 'IHDR' && length >= 8) {
        const data = await readAt(file, prefix, dataOffset, 8);
        if (!data) return null;
        const dataView = viewOf(data);
        width = dataView.getUint32(0);
        height = dataView.getUint32(4);
      } else if (kind === 'eXIf' && length <= TIFF_FIELD_LIMIT) {
        const exif = await readAt(file, prefix, dataOffset, length);
        const fields = exif && readTiffFields(exif);
        orientation = fields?.[274] || orientation;
      }
      offset = dataOffset + length + 4;
      if (kind === 'IDAT') break;
    }
    return dimensions(width, height, orientation);
  }

  async function readWebp(file, prefix) {
    let offset = 12;
    let width;
    let height;
    let orientation = 1;
    for (let count = 0; count < 64 && offset + 8 <= file.size; count += 1) {
      const chunkHeader = await readAt(file, prefix, offset, 8);
      if (!chunkHeader) break;
      const headerView = viewOf(chunkHeader);
      const kind = ascii(chunkHeader, 0, 4);
      const length = headerView.getUint32(4, true);
      const dataOffset = offset + 8;
      if (dataOffset + length > file.size) return null;
      if (kind === 'VP8X' && length >= 10) {
        const data = await readAt(file, prefix, dataOffset, 10);
        if (!data) return null;
        width = 1 + data[4] + (data[5] << 8) + (data[6] << 16);
        height = 1 + data[7] + (data[8] << 8) + (data[9] << 16);
      } else if (kind === 'VP8 ' && length >= 10) {
        const data = await readAt(file, prefix, dataOffset, 10);
        if (data && data[3] === 0x9d && data[4] === 0x01 && data[5] === 0x2a) {
          const dataView = viewOf(data);
          width ??= dataView.getUint16(6, true) & 0x3fff;
          height ??= dataView.getUint16(8, true) & 0x3fff;
        }
      } else if (kind === 'VP8L' && length >= 5) {
        const data = await readAt(file, prefix, dataOffset, 5);
        if (data && data[0] === 0x2f) {
          width ??= 1 + data[1] + ((data[2] & 0x3f) << 8);
          height ??= 1 + (data[2] >> 6) + (data[3] << 2) + ((data[4] & 0x0f) << 10);
        }
      } else if (kind === 'EXIF' && length <= TIFF_FIELD_LIMIT) {
        const exif = await readAt(file, prefix, dataOffset, length);
        if (exif) {
          const exifStart = ascii(exif, 0, 6) === 'Exif\0\0' ? 6 : 0;
          orientation = readTiffFields(exif, exifStart)?.[274] || orientation;
        }
      }
      if (kind === 'VP8 ' || kind === 'VP8L') {
        if (width && height && offset + 8 + length >= file.size) break;
      }
      offset = dataOffset + length + (length & 1);
    }
    return dimensions(width, height, orientation);
  }

  function readJpeg(prefix) {
    const view = viewOf(prefix);
    const startOfFrame = new Set([0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf]);
    let offset = 2;
    let width;
    let height;
    let orientation = 1;
    for (let count = 0; count < 4096 && offset + 2 <= prefix.length; count += 1) {
      if (prefix[offset] !== 0xff) return null;
      while (offset < prefix.length && prefix[offset] === 0xff) offset += 1;
      if (offset >= prefix.length) return null;
      const marker = prefix[offset++];
      if (marker === 0xd9 || marker === 0xda) return dimensions(width, height, orientation);
      if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd8)) continue;
      if (offset + 2 > prefix.length) return null;
      const segmentLength = view.getUint16(offset);
      if (segmentLength < 2 || offset + segmentLength > prefix.length) return null;
      const dataOffset = offset + 2;
      if (marker === 0xe1 && segmentLength >= 8 && ascii(prefix, dataOffset, 6) === 'Exif\0\0') {
        orientation = readTiffFields(prefix, dataOffset + 6)?.[274] || orientation;
      }
      if (startOfFrame.has(marker) && segmentLength >= 7) {
        height = view.getUint16(offset + 3);
        width = view.getUint16(offset + 5);
      }
      offset += segmentLength;
    }
    return dimensions(width, height, orientation);
  }

  async function readDimensions(file) {
    const prefix = new Uint8Array(await file.slice(0, Math.min(file.size, HEADER_LIMIT)).arrayBuffer());
    const signature = ascii(prefix, 0, Math.min(12, prefix.length));
    if (prefix.length >= 8 && signature.startsWith('\x89PNG\r\n\x1a\n')) {
      return readPng(file, prefix);
    }
    if (prefix.length >= 12 && signature.slice(0, 4) === 'RIFF' && signature.slice(8, 12) === 'WEBP') {
      return readWebp(file, prefix);
    }
    if (prefix.length >= 26 && signature.slice(0, 2) === 'BM') {
      const view = viewOf(prefix);
      const dibSize = view.getUint32(14, true);
      if (dibSize === 12) return dimensions(view.getUint16(18, true), view.getUint16(20, true));
      if (dibSize >= 40) return dimensions(view.getInt32(18, true), Math.abs(view.getInt32(22, true)));
      return null;
    }
    if (prefix.length >= 8 && (signature.slice(0, 2) === 'II' || signature.slice(0, 2) === 'MM')) {
      const fields = readTiffFields(prefix);
      return dimensions(fields?.[256], fields?.[257], fields?.[274]);
    }
    if (prefix.length >= 4 && prefix[0] === 0xff && prefix[1] === 0xd8) return readJpeg(prefix);
    return null;
  }

  window.ScanImageMetadata = Object.freeze({ readDimensions });
})();
