# syntax=docker/dockerfile:1.7

ARG PROFILE=full
ARG FEATURE_PACKS=
ARG REQUIRE_MODEL_FREE=0

FROM python:3.14-slim AS profile-definition
ARG PROFILE
ARG FEATURE_PACKS
ARG REQUIRE_MODEL_FREE
ARG TARGETPLATFORM
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src/i_love_open_converter/capabilities.json ./src/i_love_open_converter/capabilities.json
COPY scripts/feature_profiles.py ./scripts/feature_profiles.py
RUN case "$REQUIRE_MODEL_FREE" in 0) model_free_flag='' ;; 1) model_free_flag='--require-model-free' ;; *) echo 'REQUIRE_MODEL_FREE must be 0 or 1' >&2; exit 1 ;; esac; \
    python /app/scripts/feature_profiles.py plan \
        --profile "$PROFILE" \
        --packs "$FEATURE_PACKS" \
        --architecture "$TARGETPLATFORM" \
        $model_free_flag \
    > /app/profile-selection.json \
    && python -c "import json; from pathlib import Path; root=Path('/app/profile-selection'); root.mkdir(); [ (root / pack).touch() for pack in json.loads(Path('/app/profile-selection.json').read_text(encoding='utf-8'))['included_packs'] ]"

FROM eclipse-temurin:25-jre AS verapdf-installer
COPY --from=profile-definition /app /app
COPY docker/verapdf-install.xml /tmp/verapdf-install.xml
RUN set -eu; \
    mkdir -p /profile-assets/verapdf /profile-assets/u2net; \
    if [ -f /app/profile-selection/pdf-pdfa ] || [ -f /app/profile-selection/image-background ]; then \
        apt-get update; \
        apt-get install -y --no-install-recommends ca-certificates curl unzip; \
    fi; \
    if [ -f /app/profile-selection/pdf-pdfa ]; then \
        curl -fsSL -o /tmp/verapdf.zip https://software.verapdf.org/releases/1.30/verapdf-greenfield-1.30.4-installer.zip; \
        echo "04415ef3f149526a3048b9889723e81320ddf013bd891bcc7f0f297f3eadcc23  /tmp/verapdf.zip" | sha256sum -c -; \
        unzip -q /tmp/verapdf.zip -d /tmp; \
        java -jar /tmp/verapdf-greenfield-1.30.4/verapdf-izpack-installer-1.30.4.jar /tmp/verapdf-install.xml; \
        cp -a /opt/verapdf/. /profile-assets/verapdf/; \
    fi; \
    if [ -f /app/profile-selection/image-background ]; then \
        curl -fsSL -o /profile-assets/u2net/u2netp.onnx https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx; \
        echo "309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8  /profile-assets/u2net/u2netp.onnx" | sha256sum -c -; \
    fi; \
    rm -rf /tmp/verapdf.zip /tmp/verapdf-greenfield-1.30.4 /var/lib/apt/lists/*

FROM python:3.14-slim AS heif-builder
COPY --from=profile-definition /app /app
WORKDIR /tmp/libheif-build
RUN set -eu; \
    mkdir -p /profile-assets/heif/bin /profile-assets/heif/lib /profile-assets/heif/licenses; \
    if [ -f /app/profile-selection/image-heif ]; then \
        apt-get update; \
        apt-get install -y --no-install-recommends build-essential ca-certificates cmake curl libde265-dev libjpeg62-turbo-dev pkg-config; \
        curl -fsSL -o libheif.tar.gz https://github.com/strukturag/libheif/releases/download/v1.23.7/libheif-1.23.7.tar.gz; \
        echo "f7483e818503ea6224c8863e4a56ac02c7089021a98472c811c12aa19faf2475  libheif.tar.gz" | sha256sum -c -; \
        tar -xzf libheif.tar.gz --strip-components=1; \
        cmake -S . -B build \
            -DCMAKE_BUILD_TYPE=Release \
            -DCMAKE_INSTALL_PREFIX=/usr/local \
            -DCMAKE_INSTALL_LIBDIR=lib \
            -DENABLE_PLUGIN_LOADING=OFF \
            -DWITH_LIBDE265=ON \
            -DWITH_LIBDE265_PLUGIN=OFF \
            -DWITH_X265=OFF \
            -DWITH_X265_PLUGIN=OFF \
            -DWITH_AOM_DECODER=OFF \
            -DWITH_AOM_DECODER_PLUGIN=OFF \
            -DWITH_AOM_ENCODER=OFF \
            -DWITH_AOM_ENCODER_PLUGIN=OFF \
            -DWITH_DAV1D=OFF \
            -DWITH_DAV1D_PLUGIN=OFF \
            -DWITH_OpenH264_DECODER=OFF \
            -DWITH_OpenH264_DECODER_PLUGIN=OFF \
            -DWITH_OpenH264_ENCODER=OFF \
            -DWITH_OPENJPH_DECODER=OFF \
            -DWITH_OPENJPH_ENCODER=OFF \
            -DWITH_JPEG_DECODER=OFF \
            -DWITH_JPEG_ENCODER=ON \
            -DWITH_JPEG_ENCODER_PLUGIN=OFF \
            -DWITH_EXAMPLES=ON \
            -DWITH_EXAMPLE_HEIF_THUMB=OFF \
            -DWITH_EXAMPLE_HEIF_VIEW=OFF \
            -DWITH_GDK_PIXBUF=OFF \
            -DBUILD_TESTING=OFF \
            -DBUILD_DOCUMENTATION=OFF; \
        cmake --build build --parallel 4 --target heif-info heif-dec heif-enc; \
        cmake --install build; \
        cp /usr/local/bin/heif-info /usr/local/bin/heif-dec /profile-assets/heif/bin/; \
        cp -a /usr/local/lib/libheif.so* /profile-assets/heif/lib/; \
        cp COPYING /profile-assets/heif/licenses/COPYING; \
        cp examples/COPYING /profile-assets/heif/licenses/COPYING.examples; \
        cp /usr/share/doc/libde265-0/copyright /profile-assets/heif/licenses/libde265-copyright; \
        rm -rf /var/lib/apt/lists/*; \
    fi

FROM python:3.14-slim AS rawpy-builder
COPY --from=profile-definition /app /app
WORKDIR /tmp
RUN set -eu; \
    mkdir -p /profile-assets/rawpy/wheel /profile-assets/rawpy/lib \
        /profile-assets/rawpy/licenses/libraw /profile-assets/rawpy/licenses/rawpy; \
    if [ -f /app/profile-selection/image-raw ]; then \
        apt-get update; \
        apt-get install -y --no-install-recommends build-essential ca-certificates curl libjpeg62-turbo-dev pkg-config zlib1g-dev; \
        curl -fsSL -o libraw.tar.gz https://www.libraw.org/data/LibRaw-0.22.3.tar.gz; \
        echo "789f3c33466210a1a0907f747a97c715d21bbf4af712f257fcbbd90111b227e4  libraw.tar.gz" | sha256sum -c -; \
        mkdir libraw-source; \
        tar -xzf libraw.tar.gz --strip-components=1 -C libraw-source; \
        cd libraw-source; \
        ./configure --prefix=/usr/local --enable-shared --disable-static --disable-openmp --disable-lcms --disable-examples; \
        make -j2; \
        make install; \
        ldconfig; \
        pkg-config --modversion libraw_r; \
        cd /tmp; \
        curl -fsSL -o rawpy.tar.gz https://files.pythonhosted.org/packages/84/17/d9b34cdf64b1377e4f9d070375674276a5f68954741849592eda81c67557/rawpy-0.28.0.tar.gz; \
        echo "3176c865b786dfec4e54251759f98e5a00733035f1f256e8c09909c59b5353d2  rawpy.tar.gz" | sha256sum -c -; \
        mkdir rawpy-source; \
        tar -xzf rawpy.tar.gz --strip-components=1 -C rawpy-source; \
        python -m pip install --no-cache-dir --disable-pip-version-check \
            "numpy==2.5.5" "Cython==3.3.2" "setuptools==84.2.1" "wheel==0.48.0" "cmake==4.5.1"; \
        RAWPY_USE_SYSTEM_LIBRAW=1 python -m pip wheel --no-deps --no-build-isolation \
            --wheel-dir /profile-assets/rawpy/wheel /tmp/rawpy-source; \
        cp -a /usr/local/lib/libraw_r.so* /profile-assets/rawpy/lib/; \
        cp /tmp/libraw-source/LICENSE.LGPL /profile-assets/rawpy/licenses/libraw/LICENSE.LGPL; \
        cp /tmp/libraw-source/LICENSE.CDDL /profile-assets/rawpy/licenses/libraw/LICENSE.CDDL; \
        cp /tmp/libraw-source/COPYRIGHT /profile-assets/rawpy/licenses/libraw/COPYRIGHT; \
        cp /tmp/rawpy-source/LICENSE /profile-assets/rawpy/licenses/rawpy/LICENSE; \
        rm -rf /var/lib/apt/lists/*; \
    fi

FROM --platform=$BUILDPLATFORM python:3.13-slim AS summary-model-builder
COPY --from=profile-definition /app /app
RUN set -eu; \
    mkdir -p /profile-assets; \
    if [ -f /app/profile-selection/pdf-summary ]; then \
        apt-get update; \
        apt-get install -y --no-install-recommends ca-certificates curl; \
        python -m pip install --no-cache-dir --disable-pip-version-check \
            --index-url https://download.pytorch.org/whl/cpu "torch==2.15.0+cpu"; \
        python -m pip install --no-cache-dir --disable-pip-version-check \
            "ctranslate2==4.9.2" "sentencepiece==0.2.3" "transformers==5.27.0"; \
        ct2-transformers-converter \
            --model google/flan-t5-small \
            --revision 0fc9ddf78a1e988dac52e2dac162b0ede4fd74ab \
            --quantization int8 \
            --output_dir /tmp/summary-model; \
        mkdir -p /profile-assets/summary; \
        cp -a /tmp/summary-model/. /profile-assets/summary/; \
        curl -fsSL --retry 3 \
            -o /profile-assets/summary/spiece.model \
            https://huggingface.co/google/flan-t5-small/resolve/0fc9ddf78a1e988dac52e2dac162b0ede4fd74ab/spiece.model; \
        rm -rf /tmp/summary-model /var/lib/apt/lists/*; \
    fi

FROM python:3.14-slim AS app-builder
ARG PROFILE
ARG FEATURE_PACKS
ARG REQUIRE_MODEL_FREE
ARG TARGETPLATFORM

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ORT_DISABLE_TELEMETRY=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

WORKDIR /app
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /uvx /bin/
COPY pyproject.toml uv.lock README.md README.pt-BR.md LICENSE THIRD_PARTY_NOTICES.md ./
COPY licenses ./licenses
COPY scripts/feature_profiles.py ./scripts/feature_profiles.py
COPY --from=profile-definition /app/profile-selection /app/profile-selection
COPY src/i_love_open_converter ./profile-source
RUN case "$REQUIRE_MODEL_FREE" in 0) model_free_flag='' ;; 1) model_free_flag='--require-model-free' ;; *) exit 1 ;; esac; \
    python scripts/feature_profiles.py prepare \
        --profile "$PROFILE" \
        --packs "$FEATURE_PACKS" \
        $model_free_flag \
        --architecture "$TARGETPLATFORM" \
        --manifest /app/profile-source/capabilities.json \
        --source-root /app/profile-source \
        --output-root /app/src/i_love_open_converter \
        --selection-output /app/profile-selection.json \
    && rm -rf /app/profile-source
COPY docker/install_translation_models.py /app/docker/install_translation_models.py
RUN set -eu; \
    mkdir -p /opt/translation-models; \
    if [ -f /app/profile-selection/pdf-translation ]; then \
        python /app/docker/install_translation_models.py; \
    fi
RUN --mount=type=cache,target=/root/.cache/uv \
    case "$REQUIRE_MODEL_FREE" in 0) model_free_flag='' ;; 1) model_free_flag='--require-model-free' ;; *) exit 1 ;; esac; \
    uv run --no-project python scripts/feature_profiles.py sync \
        --profile "$PROFILE" --packs "$FEATURE_PACKS" \
        $model_free_flag \
        --manifest /app/src/i_love_open_converter/capabilities.json
COPY --from=rawpy-builder /profile-assets/rawpy/wheel /tmp/rawpy-wheel
RUN if uv run --no-project python -c "from pathlib import Path; raise SystemExit(0 if any(Path('/tmp/rawpy-wheel').glob('rawpy-*.whl')) else 1)"; then \
        uv pip install --python /app/.venv/bin/python --reinstall-package rawpy --no-deps /tmp/rawpy-wheel/rawpy-*.whl; \
    fi; \
    rm -rf /tmp/rawpy-wheel

FROM python:3.14-slim AS runtime
ARG REQUIRE_MODEL_FREE

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ORT_DISABLE_TELEMETRY=1

WORKDIR /app
COPY --from=app-builder /app/profile-selection.json /app/profile-selection.json
COPY docker/install_profile_packages.py /tmp/install_profile_packages.py
COPY docker/install_profile_assets.py /tmp/install_profile_assets.py
RUN python /tmp/install_profile_packages.py /app/profile-selection.json \
    && python -m pip uninstall -y pip \
    && python -c "import importlib.util; assert importlib.util.find_spec('pip') is None" \
    && rm -f /tmp/install_profile_packages.py \
    && rm -rf \
        /var/lib/apt/lists/*

COPY --from=verapdf-installer /profile-assets/ /profile-assets/
COPY --from=heif-builder /profile-assets/ /profile-assets/
COPY --from=rawpy-builder /profile-assets/ /profile-assets/
COPY --from=summary-model-builder /profile-assets/ /profile-assets/
COPY --from=app-builder /app/.venv /app/.venv
COPY --from=app-builder /app/src /app/src
COPY --from=app-builder /app/THIRD_PARTY_NOTICES.md /app/THIRD_PARTY_NOTICES.md
COPY --from=app-builder /app/licenses /app/licenses
COPY --from=app-builder /opt/translation-models /opt/translation-models
RUN python /tmp/install_profile_assets.py /app/profile-selection.json \
    && ldconfig \
    && rm -f /tmp/install_profile_assets.py \
    && rm -rf /profile-assets

ENV VERAPDF_BIN=/opt/verapdf/verapdf \
    U2NET_HOME=/opt/u2net \
    LOCAL_SUMMARY_MODEL_DIR=/opt/local-summary-model \
    TRANSLATION_MODEL_DIR=/opt/translation-models

COPY docker/profile-smoke.py /tmp/profile-smoke.py
RUN --network=none /app/.venv/bin/python /tmp/profile-smoke.py
COPY docker/check_model_free.py /tmp/check_model_free.py
RUN --network=none if [ "$REQUIRE_MODEL_FREE" = 1 ]; then /app/.venv/bin/python /tmp/check_model_free.py; fi \
    && rm /tmp/check_model_free.py

FROM scratch AS smoke-fixtures
COPY tests/fixtures/raw/Canon-EOS-D60.CRW tests/fixtures/heic/example.heic /smoke-fixtures/

FROM runtime AS image
ARG PROFILE
COPY docker/ocr-smoke.py /tmp/ocr-smoke.py
COPY docker/translation-smoke.py /tmp/translation-smoke.py
COPY docker/summary-smoke.py /tmp/summary-smoke.py
COPY docker/image-profile-smoke.py /tmp/image-profile-smoke.py
COPY docker/pdf-profile-smoke.py /tmp/pdf-profile-smoke.py
COPY docker/html-to-pdf-smoke.py /tmp/html-to-pdf-smoke.py
COPY docker/runtime-smoke.py /tmp/runtime-smoke.py
RUN --mount=type=bind,from=smoke-fixtures,source=/smoke-fixtures,target=/app/smoke-fixtures,ro \
    --network=none \
    set -eu; \
    if [ "$PROFILE" = "full" ]; then \
        /app/.venv/bin/python /tmp/ocr-smoke.py \
        && /app/.venv/bin/python /tmp/translation-smoke.py \
        && /app/.venv/bin/python /tmp/summary-smoke.py \
        && OFFICE_NETWORK_ISOLATED=1 /app/.venv/bin/python /tmp/runtime-smoke.py \
        && OFFICE_NETWORK_ISOLATED=1 /app/.venv/bin/python /tmp/html-to-pdf-smoke.py; \
    elif [ "$PROFILE" = "images" ]; then \
        OFFICE_NETWORK_ISOLATED=1 /app/.venv/bin/python /tmp/image-profile-smoke.py; \
    elif [ "$PROFILE" = "pdf" ]; then \
        /app/.venv/bin/python /tmp/pdf-profile-smoke.py; \
    fi; \
    rm -f /tmp/ocr-smoke.py /tmp/translation-smoke.py /tmp/summary-smoke.py \
        /tmp/image-profile-smoke.py /tmp/pdf-profile-smoke.py \
        /tmp/runtime-smoke.py /tmp/html-to-pdf-smoke.py /tmp/profile-smoke.py; \
    rmdir /app/smoke-fixtures 2>/dev/null || true

EXPOSE 8080
CMD ["/app/.venv/bin/uvicorn", "i_love_open_converter.main:app", "--host", "0.0.0.0", "--port", "8080"]
