variable "FEATURE_PACKS" {
  default = ""
}

group "default" {
  targets = ["full"]
}

target "base" {
  context    = "."
  dockerfile = "Dockerfile"
  target     = "image"
}

target "full" {
  inherits = ["base"]
  args = {
    PROFILE = "full"
  }
  tags = ["i-love-open-converter:full"]
}

target "images" {
  inherits = ["base"]
  args = {
    PROFILE = "images"
  }
  tags = ["i-love-open-converter:images"]
}

target "pdf" {
  inherits = ["base"]
  args = {
    PROFILE = "pdf"
  }
  tags = ["i-love-open-converter:pdf"]
}

target "custom" {
  inherits = ["base"]
  args = {
    PROFILE       = "custom"
    FEATURE_PACKS = "${FEATURE_PACKS}"
  }
  tags = ["i-love-open-converter:custom"]
}
