"""Build the standalone P5 downloader used by the Stable and Downloader workflows."""

from pathlib import Path
import zipfile


def package_downloader(destination: Path) -> None:
    """Package the small standalone client, independent of Core and model ZIPs."""
    source = Path(__file__).resolve().parent / "visionworkshop-downloader"
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in ("download.cmd", "download.ps1", "README.md", "VERSION"):
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            archive.writestr(info, (source / name).read_bytes())


if __name__ == '__main__':
  raise SystemExit('Retired. Use the VisionWorkshop P5 workflow: visionworkshop-p5-stable.yml')
