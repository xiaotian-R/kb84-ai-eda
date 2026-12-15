"""Install only the known N32H47x algorithm into this package. No USB access."""
import argparse
import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = ("https://www.nsing.com.sg/uploads/Microcontrollers/Common_Platform/"
       "Soft_Development_Platform/JLink_tool_adds_Nations_chip_V1.8.0.zip")
ARCHIVE = "684a786fc2e5daa3d8a78af1f84c0edae14f29bfc22538d898ba9db9b43af060"
LOADER = "c6a0e22e1a8d8f3c9448e9eec0deace027cb4e9f94ec7e9dece422c3d11306c9"
RELATIVE = "Devices/Nationstech/N32H47x_512.FLM"
TARGET = Path(__file__).resolve().parent / "jlink" / RELATIVE
MAX_BYTES = 5 * 1024 * 1024


def verify(data, digest, label):
    actual = hashlib.sha256(data).hexdigest()
    if actual != digest:
        raise ValueError(f"Unexpected {label} SHA256 {actual}. See docs/FLASH.md.")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--check", action="store_true", help="Verify the installed local FLM")
    choice.add_argument("--download", action="store_true", help="Fetch Nations J-Link patch V1.8.0")
    choice.add_argument("--from-file", type=Path, help="Use original patch ZIP or the matching FLM")
    args = parser.parse_args()
    if args.check:
        if not TARGET.is_file():
            raise ValueError("Loader missing. Use --download or --from-file. See docs/FLASH.md.")
        verify(TARGET.read_bytes(), LOADER, "installed FLM")
    else:
        if args.download:
            print("Downloading", URL)
            with urllib.request.urlopen(URL, timeout=30) as source:
                data = source.read(MAX_BYTES + 1)
        else:
            with args.from_file.open("rb") as source:
                data = source.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Input too large for supported patch")
        if args.download or data.startswith(b"PK"):
            verify(data, ARCHIVE, "patch ZIP")
            with zipfile.ZipFile(io.BytesIO(data)) as patch:
                data = patch.read("JLinkV7.7 and above/" + RELATIVE)
        verify(data, LOADER, "FLM")
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        if TARGET.exists():
            verify(TARGET.read_bytes(), LOADER, "existing FLM")
        else:
            with TARGET.open("xb") as stream:
                stream.write(data)
        verify(TARGET.read_bytes(), LOADER, "installed FLM")
    print("PASS:", RELATIVE, LOADER)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, zipfile.BadZipFile, KeyError) as error:
        sys.exit(str(error))
