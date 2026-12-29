import runpy
import shutil
import subprocess
from pathlib import Path


def test_build_info_preserves_version_and_checkout_path(tmp_path):
    checkout = tmp_path / "build scripts"
    (checkout / "app").mkdir(parents=True)
    (checkout / "scripts").mkdir()
    script = "scripts/generate-build-info.sh"
    shutil.copy(Path(__file__).resolve().parents[1] / script, checkout / script)
    version = 'release/a"b'
    subprocess.run([checkout / script, "abc123", version], cwd=tmp_path, check=True)

    info = runpy.run_path(str(checkout / "app/build_info.py"))
    assert info["SHA1"] == "abc123"
    assert info["VERSION"] == version
    assert info["BUILD_TIME"].isdigit()
