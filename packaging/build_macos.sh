#!/usr/bin/env bash
# Build standalone or lightweight macOS VibeDoc.app, .zip, and .dmg packages.
#
# Examples:
#   ./packaging/build_macos.sh --arch arm64                    # Standalone Apple Silicon (.dmg + .zip, bundled Python 3.12)
#   ./packaging/build_macos.sh --arch x64                      # Standalone Intel Mac (.dmg + .zip, bundled Python 3.12)
#   ./packaging/build_macos.sh --mode dev-launcher             # Rebuild local repo VibeDoc.app universal binary in-place
#   ./packaging/build_macos.sh --mode lightweight --arch universal  # Lightweight universal .app (uses system Python 3.9+)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

VERSION="$(tr -d '[:space:]' < "${ROOT_DIR}/VERSION")"
HOST_ARCH="$(uname -m)"
if [[ "${HOST_ARCH}" == "arm64" ]]; then
  ARCH="arm64"
else
  ARCH="x64"
fi

MODE="standalone"
SHELL_TYPE="swiftui"
PYTHON_MINOR="3.12"
PYTHON_RELEASE_TAG="${VIBEDOC_PYTHON_RELEASE_TAG:-latest}"
PYTHON_TARBALL="${VIBEDOC_PYTHON_TARBALL:-}"
OUTPUT_DIR="${ROOT_DIR}/dist"
CACHE_DIR="${ROOT_DIR}/.cache/packaging"
BUILD_DMG=1
BUILD_ZIP=1
SIGN_IDENTITY="${APPLE_SIGNING_IDENTITY:--}"
SKIP_SMOKE=0

usage() {
  cat <<EOF
Usage: $0 [options]

Options:
  --arch <arm64|x64|universal>     Target architecture (default: host arch '${ARCH}')
  --mode <standalone|lightweight|dev-launcher>
                                   standalone: self-contained .app with embedded Python 3.12 (default)
                                   lightweight: self-contained app source using system Python 3.9+
                                   dev-launcher: only recompile repo VibeDoc.app universal binary
  --shell <swiftui|objc>           Native macOS shell implementation:
                                   swiftui: native SwiftUI window/toolbar/settings (macOS 13+, default)
                                   objc: legacy Cocoa Objective-C shell (macOS 12+)
  --version <x.y.z>                Override version (default: ${VERSION} from VERSION)
  --python-release-tag <tag>       python-build-standalone release tag (default: latest)
  --python-tarball <path>          Use a pre-downloaded python-build-standalone .tar.gz
  --output-dir <dir>               Output directory (default: dist)
  --sign <identity>                Codesign identity (default: '-' ad-hoc)
  --no-dmg                         Skip creating .dmg
  --no-zip                         Skip creating .zip
  --skip-smoke                     Skip runtime smoke test
  -h, --help                       Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --arch) ARCH="$2"; shift 2 ;;
    --mode) MODE="$2"; shift 2 ;;
    --shell) SHELL_TYPE="$2"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    --python-release-tag) PYTHON_RELEASE_TAG="$2"; shift 2 ;;
    --python-tarball) PYTHON_TARBALL="$2"; shift 2 ;;
    --output-dir) OUTPUT_DIR="$2"; shift 2 ;;
    --sign) SIGN_IDENTITY="$2"; shift 2 ;;
    --no-dmg) BUILD_DMG=0; shift ;;
    --no-zip) BUILD_ZIP=0; shift ;;
    --skip-smoke) SKIP_SMOKE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

case "${SHELL_TYPE}" in
  swiftui|objc) ;;
  *) echo "Unsupported --shell: ${SHELL_TYPE} (expected 'swiftui' or 'objc')" >&2; exit 2 ;;
esac

case "${ARCH}" in
  arm64|aarch64) ARCH="arm64"; CLANG_ARCHS=(-arch arm64); PY_TRIPLE="aarch64-apple-darwin" ;;
  x64|x86_64)    ARCH="x64";   CLANG_ARCHS=(-arch x86_64); PY_TRIPLE="x86_64-apple-darwin" ;;
  universal)     ARCH="universal"; CLANG_ARCHS=(-arch arm64 -arch x86_64); PY_TRIPLE="" ;;
  *) echo "Unsupported --arch: ${ARCH}" >&2; exit 2 ;;
esac

if [[ "${MODE}" == "standalone" && "${ARCH}" == "universal" ]]; then
  echo "Standalone mode embeds an architecture-specific Python runtime; use --arch arm64 or --arch x64." >&2
  exit 2
fi

compile_launcher() {
  local output_bin="$1"
  shift
  local arch_flags=("$@")
  mkdir -p "$(dirname "${output_bin}")"

  if [[ "${SHELL_TYPE}" == "swiftui" ]]; then
    local swift_sources=(
      "${ROOT_DIR}/macos/VibeDocSwiftUI/AppState.swift"
      "${ROOT_DIR}/macos/VibeDocSwiftUI/BackendManager.swift"
      "${ROOT_DIR}/macos/VibeDocSwiftUI/WebViewContainer.swift"
      "${ROOT_DIR}/macos/VibeDocSwiftUI/SettingsView.swift"
      "${ROOT_DIR}/macos/VibeDocSwiftUI/VibeDocApp.swift"
    )
    local target_archs=()
    local prev=""
    for tok in "${arch_flags[@]}"; do
      if [[ "${prev}" == "-arch" ]]; then
        target_archs+=("${tok}")
      fi
      prev="${tok}"
    done

    local module_cache="/tmp/vibedoc-swift-module-cache"
    mkdir -p "${module_cache}"
    echo "==> Compiling macOS SwiftUI native shell (${target_archs[*]}) -> ${output_bin}"
    if [[ "${#target_archs[@]}" -eq 1 ]]; then
      swiftc -O -parse-as-library \
        -module-cache-path "${module_cache}" \
        -target "${target_archs[0]}-apple-macos13.0" \
        -framework SwiftUI -framework AppKit -framework WebKit \
        "${swift_sources[@]}" \
        -o "${output_bin}"
    else
      local tmp_dir
      tmp_dir="$(mktemp -d "/tmp/vibedoc-swiftui-build.XXXXXX")"
      local slices=()
      for a in "${target_archs[@]}"; do
        local slice="${tmp_dir}/VibeDoc.${a}"
        echo "    -> swiftc (${a}-apple-macos13.0)"
        swiftc -O -parse-as-library \
          -module-cache-path "${module_cache}" \
          -target "${a}-apple-macos13.0" \
          -framework SwiftUI -framework AppKit -framework WebKit \
          "${swift_sources[@]}" \
          -o "${slice}"
        slices+=("${slice}")
      done
      lipo -create "${slices[@]}" -output "${output_bin}"
      rm -rf "${tmp_dir}"
    fi
  else
    echo "==> Compiling macOS Objective-C launcher (${arch_flags[*]}) -> ${output_bin}"
    clang -Wall -Wextra -O2 "${arch_flags[@]}" \
      -mmacosx-version-min=12.0 -fobjc-arc \
      -framework Cocoa -framework WebKit \
      "${ROOT_DIR}/macos/VibeDocLauncher.m" \
      -o "${output_bin}"
  fi
}

write_info_plist() {
  local plist_path="$1"
  local ver="$2"
  local min_macos="13.0"
  if [[ "${SHELL_TYPE}" == "objc" ]]; then
    min_macos="12.0"
  fi
  local build_num
  build_num="$(echo "${ver}" | awk -F. '{ printf "%d", ($1 * 10000) + ($2 * 100) + $3 }')"
  cat > "${plist_path}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>CFBundleDisplayName</key>
	<string>VibeDoc</string>
	<key>CFBundleExecutable</key>
	<string>VibeDoc</string>
	<key>CFBundleIconFile</key>
	<string>AppIcon</string>
	<key>CFBundleIdentifier</key>
	<string>com.vibedoc.editor</string>
	<key>CFBundleName</key>
	<string>VibeDoc</string>
	<key>CFBundlePackageType</key>
	<string>APPL</string>
	<key>CFBundleShortVersionString</key>
	<string>${ver%%[-+]*}</string>
	<key>VibeDocVersion</key>
	<string>${ver}</string>
	<key>CFBundleVersion</key>
	<string>${build_num}</string>
	<key>LSMinimumSystemVersion</key>
	<string>${min_macos}</string>
	<key>NSHighResolutionCapable</key>
	<true/>
	<key>NSHumanReadableCopyright</key>
	<string>Copyright © 2026 Zhenyu He. Licensed under GPL-3.0-only.</string>
	<key>NSAppTransportSecurity</key>
	<dict>
		<key>NSAllowsLocalNetworking</key>
		<true/>
	</dict>
</dict>
</plist>
EOF
}

if [[ "${MODE}" == "dev-launcher" ]]; then
  compile_launcher "${ROOT_DIR}/VibeDoc.app/Contents/MacOS/VibeDoc" -arch arm64 -arch x86_64
  write_info_plist "${ROOT_DIR}/VibeDoc.app/Contents/Info.plist" "${VERSION}"
  codesign --force --sign "${SIGN_IDENTITY}" "${ROOT_DIR}/VibeDoc.app"
  echo "==> Rebuilt local dev VibeDoc.app (${SHELL_TYPE}, universal, v${VERSION})"
  exit 0
fi

download_standalone_python() {
  local triple="$1"
  mkdir -p "${CACHE_DIR}"

  if [[ -n "${PYTHON_TARBALL}" ]]; then
    if [[ ! -f "${PYTHON_TARBALL}" ]]; then
      echo "Provided --python-tarball does not exist: ${PYTHON_TARBALL}" >&2
      exit 1
    fi
    echo "${PYTHON_TARBALL}"
    return
  fi

  local api_url
  if [[ "${PYTHON_RELEASE_TAG}" == "latest" ]]; then
    api_url="https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest"
  else
    api_url="https://api.github.com/repos/astral-sh/python-build-standalone/releases/tags/${PYTHON_RELEASE_TAG}"
  fi

  local meta_file="${CACHE_DIR}/pbs_release_${PYTHON_RELEASE_TAG}.json"
  local curl_auth=()
  if [[ -n "${GITHUB_TOKEN:-}" ]]; then
    curl_auth=(-H "Authorization: Bearer ${GITHUB_TOKEN}")
  fi

  echo "==> Querying astral-sh/python-build-standalone (${PYTHON_RELEASE_TAG}) for Python ${PYTHON_MINOR} (${triple})..." >&2
  curl -fsSL -H "Accept: application/vnd.github+json" "${curl_auth[@]}" "${api_url}" -o "${meta_file}"

  local asset_info
  asset_info="$(python3 - "${meta_file}" "${PYTHON_MINOR}" "${triple}" <<'PYEOF'
import json, sys
meta_path, py_minor, triple = sys.argv[1], sys.argv[2], sys.argv[3]
data = json.load(open(meta_path, encoding="utf-8"))
assets = data.get("assets", [])

def pick(suffix):
    cands = [
        a for a in assets
        if a["name"].startswith(f"cpython-{py_minor}.")
        and a["name"].endswith(f"-{triple}-{suffix}")
    ]
    cands.sort(key=lambda a: a["name"], reverse=True)
    return cands[0] if cands else None

chosen = pick("install_only_stripped.tar.gz") or pick("install_only.tar.gz")
if not chosen:
    sys.exit(f"Could not find cpython-{py_minor}.* for {triple} in release {data.get('tag_name')}")

sha_name = chosen["name"] + ".sha256"
sha_asset = next((a for a in assets if a["name"] == sha_name), None)
print(chosen["name"])
print(chosen["browser_download_url"])
print(sha_asset["browser_download_url"] if sha_asset else "")
PYEOF
)"

  local asset_name asset_url sha_url
  asset_name="$(echo "${asset_info}" | sed -n '1p')"
  asset_url="$(echo "${asset_info}" | sed -n '2p')"
  sha_url="$(echo "${asset_info}" | sed -n '3p')"

  local cached_tar="${CACHE_DIR}/${asset_name}"
  if [[ ! -f "${cached_tar}" ]]; then
    echo "==> Downloading ${asset_name}..." >&2
    curl -fsSL -L "${asset_url}" -o "${cached_tar}.tmp"
    mv "${cached_tar}.tmp" "${cached_tar}"
  else
    echo "==> Reusing cached ${cached_tar}" >&2
  fi

  if [[ -n "${sha_url}" ]]; then
    local expected_sha actual_sha
    expected_sha="$(curl -fsSL -L "${sha_url}" | awk '{print $1}')"
    actual_sha="$(shasum -a 256 "${cached_tar}" | awk '{print $1}')"
    if [[ "${expected_sha}" != "${actual_sha}" ]]; then
      echo "SHA-256 mismatch for ${asset_name}! expected=${expected_sha} actual=${actual_sha}" >&2
      rm -f "${cached_tar}"
      exit 1
    fi
    echo "==> Verified SHA-256: ${actual_sha}" >&2
  fi

  echo "${cached_tar}"
}

trim_embedded_python() {
  local py_dir="$1"
  echo "==> Trimming embedded Python runtime to minimize app size..."
  local lib_dir
  lib_dir="$(find "${py_dir}/lib" -maxdepth 1 -type d -name 'python3.*' | head -n 1)"
  rm -rf "${py_dir}/include" "${py_dir}/share" "${py_dir}/lib/pkgconfig" "${py_dir}/lib/tcl"* "${py_dir}/lib/tk"* "${py_dir}/lib/itcl"* "${py_dir}/lib/tdbc"* 2>/dev/null || true
  if [[ -n "${lib_dir}" ]]; then
    rm -rf \
      "${lib_dir}/test" \
      "${lib_dir}/idlelib" \
      "${lib_dir}/tkinter" \
      "${lib_dir}/turtledemo" \
      "${lib_dir}/ensurepip" \
      "${lib_dir}/lib2to3" \
      "${lib_dir}/pydoc_data" \
      "${lib_dir}/distutils" \
      "${lib_dir}/unittest" \
      "${lib_dir}/site-packages/pip"* \
      "${lib_dir}/site-packages/setuptools"* \
      "${lib_dir}/site-packages/wheel"* 2>/dev/null || true
    find "${lib_dir}" -maxdepth 1 -type d -name 'config-*' -exec rm -rf {} + 2>/dev/null || true
  fi
  rm -f "${py_dir}/bin/pip"* "${py_dir}/bin/idle"* "${py_dir}/bin/pydoc"* "${py_dir}/bin/2to3"* "${py_dir}/bin/"*-config 2>/dev/null || true
  find "${py_dir}" -name '*.a' -delete 2>/dev/null || true
  find "${py_dir}" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
  find "${py_dir}" -name '*.pyc' -delete 2>/dev/null || true
}

sign_app_bundle() {
  local app_bundle="$1"
  echo "==> Signing ${app_bundle} with identity '${SIGN_IDENTITY}'..."
  local sign_opts=(--force --sign "${SIGN_IDENTITY}")
  if [[ "${SIGN_IDENTITY}" != "-" ]]; then
    sign_opts+=(--options runtime --timestamp)
  fi

  # Sign nested Mach-O binaries/libraries inside embedded Python before signing the outer .app bundle
  if [[ -d "${app_bundle}/Contents/Resources/python" ]]; then
    while IFS= read -r -d '' bin_file; do
      codesign "${sign_opts[@]}" "${bin_file}" >/dev/null 2>&1 || true
    done < <(find "${app_bundle}/Contents/Resources/python" -type f \( -name '*.dylib' -o -name '*.so' -o -path '*/bin/python*' \) -print0)
  fi

  codesign "${sign_opts[@]}" "${app_bundle}/Contents/MacOS/VibeDoc"
  codesign "${sign_opts[@]}" "${app_bundle}"
  codesign --verify --deep --strict "${app_bundle}"
}

STAGE_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/vibedoc-macos-build.XXXXXX")"
trap 'rm -rf "${STAGE_ROOT}"' EXIT

APP_BUNDLE="${STAGE_ROOT}/VibeDoc.app"
mkdir -p "${APP_BUNDLE}/Contents/MacOS" "${APP_BUNDLE}/Contents/Resources/app"

# 1. Native launcher binary + Info.plist + Icon
compile_launcher "${APP_BUNDLE}/Contents/MacOS/VibeDoc" "${CLANG_ARCHS[@]}"
write_info_plist "${APP_BUNDLE}/Contents/Info.plist" "${VERSION}"
cp "${ROOT_DIR}/VibeDoc.app/Contents/Resources/AppIcon.icns" "${APP_BUNDLE}/Contents/Resources/AppIcon.icns"

# 2. Bundle clean VibeDoc Python + Web UI sources into Resources/app
echo "==> Staging VibeDoc application sources..."
rsync -a --files-from="${SCRIPT_DIR}/app-files.txt" \
  "${ROOT_DIR}/" "${APP_BUNDLE}/Contents/Resources/app/"
# The release tag or an explicit --version may override the source VERSION.
printf '%s\n' "${VERSION}" > "${APP_BUNDLE}/Contents/Resources/app/VERSION"
xattr -cr "${APP_BUNDLE}" 2>/dev/null || true

# 3. Embed standalone Python runtime (when mode == standalone)
if [[ "${MODE}" == "standalone" ]]; then
  TARBALL="$(download_standalone_python "${PY_TRIPLE}")"
  echo "==> Extracting standalone Python into VibeDoc.app/Contents/Resources/python..."
  tar -xzf "${TARBALL}" -C "${APP_BUNDLE}/Contents/Resources"
  if [[ ! -x "${APP_BUNDLE}/Contents/Resources/python/bin/python3" ]]; then
    echo "Expected python/bin/python3 inside extracted tarball ${TARBALL}" >&2
    exit 1
  fi
  trim_embedded_python "${APP_BUNDLE}/Contents/Resources/python"
fi

# 4. Codesign bundle
sign_app_bundle "${APP_BUNDLE}"

# 5. Smoke test when target architecture can execute on this host
HOST_NORM="$([[ "${HOST_ARCH}" == "arm64" ]] && echo "arm64" || echo "x64")"
if [[ "${SKIP_SMOKE}" -eq 0 && ( "${ARCH}" == "${HOST_NORM}" || "${ARCH}" == "universal" ) ]]; then
  echo "==> Running standalone bundle smoke test..."
  SMOKE_PYTHON="${APP_BUNDLE}/Contents/Resources/python/bin/python3"
  if [[ ! -x "${SMOKE_PYTHON}" ]]; then
    SMOKE_PYTHON="/usr/bin/python3"
  fi
  SMOKE_DATA_DIR="${STAGE_ROOT}/smoke_data"
  SMOKE_PORT=18765
  PYTHONDONTWRITEBYTECODE=1 VIBEDOC_PACKAGED=1 VIBEDOC_DATA_DIR="${SMOKE_DATA_DIR}" PYTHONNOUSERSITE=1 PYTHONUTF8=1 \
    "${SMOKE_PYTHON}" "${APP_BUNDLE}/Contents/Resources/app/app.py" --no-window --port "${SMOKE_PORT}" &
  SMOKE_PID=$!
  SMOKE_OK=0
  for _ in $(seq 1 40); do
    if curl --noproxy '*' -fsS "http://127.0.0.1:${SMOKE_PORT}/api/health" > "${STAGE_ROOT}/health.json" 2>/dev/null; then
      SMOKE_OK=1
      break
    fi
    sleep 0.15
  done
  if [[ "${SMOKE_OK}" -eq 1 ]]; then
    curl --noproxy '*' -fsS "http://127.0.0.1:${SMOKE_PORT}/api/workspace" > "${STAGE_ROOT}/workspace.json"
  fi
  kill "${SMOKE_PID}" 2>/dev/null || true
  wait "${SMOKE_PID}" 2>/dev/null || true

  if [[ "${SMOKE_OK}" -ne 1 ]]; then
    echo "Smoke test FAILED: backend did not become healthy." >&2
    exit 1
  fi
  python3 - "${STAGE_ROOT}/health.json" "${STAGE_ROOT}/workspace.json" "${VERSION}" <<'PYEOF'
import json, sys
health = json.load(open(sys.argv[1], encoding="utf-8"))
ws = json.load(open(sys.argv[2], encoding="utf-8"))
expected_ver = sys.argv[3]
assert health.get("ok") is True, f"Unexpected health: {health}"
assert health.get("version") == expected_ver, f"Version mismatch: {health.get('version')} != {expected_ver}"
assert health.get("packaged") is True, f"Expected packaged=True: {health}"
assert ws.get("ok") is True and len(ws.get("files", [])) > 0, f"Workspace failed: {ws}"
print(f"Smoke test PASSED: v{health['version']} ({len(ws['files'])} example files ready)")
PYEOF
fi

# 6. Package .zip and .dmg
mkdir -p "${OUTPUT_DIR}"
SUFFIX="${ARCH}"
if [[ "${MODE}" == "lightweight" ]]; then
  SUFFIX="${ARCH}-lightweight"
fi
BASE_NAME="VibeDoc-${VERSION}-macOS-${SUFFIX}"

if [[ "${BUILD_ZIP}" -eq 1 ]]; then
  ZIP_PATH="${OUTPUT_DIR}/${BASE_NAME}.zip"
  rm -f "${ZIP_PATH}"
  echo "==> Creating ${ZIP_PATH}..."
  ditto -c -k --sequesterRsrc --keepParent "${APP_BUNDLE}" "${ZIP_PATH}"
fi

if [[ "${BUILD_DMG}" -eq 1 ]]; then
  DMG_STAGE="${STAGE_ROOT}/dmg_root"
  mkdir -p "${DMG_STAGE}"
  ditto "${APP_BUNDLE}" "${DMG_STAGE}/VibeDoc.app"
  ln -s /Applications "${DMG_STAGE}/Applications"

  DMG_PATH="${OUTPUT_DIR}/${BASE_NAME}.dmg"
  rm -f "${DMG_PATH}"
  echo "==> Creating ${DMG_PATH}..."
  hdiutil create \
    -volname "VibeDoc ${VERSION}" \
    -srcfolder "${DMG_STAGE}" \
    -ov \
    -format UDZO \
    "${DMG_PATH}" >/dev/null
fi

echo "==> Done! Artifacts in ${OUTPUT_DIR}:"
ls -lh "${OUTPUT_DIR}/${BASE_NAME}."* 2>/dev/null || true
