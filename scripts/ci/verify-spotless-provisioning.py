"""Exercise real Spotless resolution and formatting in a disposable Java project.

The legacy plugin registers a named dependency configuration. Keeping that name
occupied reproduces the observed collision deterministically; it does not claim
to reproduce the original runner's first trigger. No AWS, Docker or app calls.
"""

import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
GOOD = """package probe;

public class Example {
  public int value() {
    return 1;
  }
}
"""
BAD = "package probe; import java.util.List; public class Example{public int value(){return 1;}}\n"


def main():
    """Check fresh/repeated resolution, format rejection, and repair of a fixture."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    build = (ROOT / "build.gradle").read_text(encoding="utf-8")
    plugin = re.search(r"id 'com.diffplug.spotless' version '([^']+)'", build)
    if not plugin or "spotless {" not in build:
        raise RuntimeError("Cannot locate the project's Spotless contract")
    # Use the actual production build's formatting steps, not an imitation.
    formatting = "spotless {" + build.split("spotless {", 1)[1]
    scratch = ROOT / "build" / "spotless-provisioning-regression"
    scratch.mkdir(parents=True, exist_ok=True)
    logs = scratch / "logs"
    logs.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fixture-", dir=scratch) as directory:
        project = Path(directory).resolve()
        if not project.is_relative_to(scratch.resolve()):
            raise RuntimeError("Fixture escaped the designated build directory")
        (project / "settings.gradle").write_text("rootProject.name = 'spotless-probe'\n", encoding="utf-8")
        (project / "build.gradle").write_text(
            "plugins { id 'java'; id 'com.diffplug.spotless' version '"
            + plugin.group(1)
            + "' }\nrepositories { mavenCentral() }\n"
            # Name from the preserved CI failure, in the project configuration container.
            + "configurations.create('spotless865488016')\n"
            + formatting,
            encoding="utf-8",
        )
        source = project / "src" / "main" / "java" / "probe" / "Example.java"
        source.parent.mkdir(parents=True)
        source.write_text(GOOD, encoding="utf-8")
        wrapper = ROOT / ("gradlew.bat" if os.name == "nt" else "gradlew")
        command = ([str(wrapper)] if wrapper.suffix == ".bat" else ["sh", str(wrapper)]) + [
            "--no-daemon", "--max-workers=2", "--no-configuration-cache",
            "--no-build-cache", "--rerun-tasks", "--stacktrace", "-p", str(project),
        ]
        if args.offline:
            command.append("--offline")

        def run(label, task, expected_success=True):
            try:
                result = subprocess.run(command + [task], cwd=ROOT, capture_output=True,
                                        text=True, encoding="utf-8", errors="replace", timeout=240)
            except subprocess.TimeoutExpired as exc:
                # TimeoutExpired can contain bytes even when text=True was requested.
                output = "".join(
                    part.decode("utf-8", errors="replace") if isinstance(part, bytes) else part or ""
                    for part in (exc.stdout, exc.stderr)
                )
                (logs / (label + ".log")).write_text(output, encoding="utf-8")
                print(output, flush=True)
                raise
            output = result.stdout + result.stderr
            (logs / (label + ".log")).write_text(output, encoding="utf-8")
            if (result.returncode == 0) != expected_success:
                print(output)
                raise RuntimeError(f"{label}: unexpected exit {result.returncode}")
            if not expected_success and "format violations" not in output:
                print(output)
                raise RuntimeError("Malformed fixture failed for a reason other than formatting")
            print(f"PASS {label}", flush=True)

        run("occupied-configuration", "spotlessCheck")
        run("repeated-resolution", "spotlessCheck")
        source.write_text(BAD, encoding="utf-8")
        run("bad-format-rejected", "spotlessCheck", expected_success=False)
        run("fixture-apply", "spotlessApply")
        if source.read_text(encoding="utf-8") != GOOD:
            raise RuntimeError("Formatter output or unused-import removal changed")
        run("repaired-fixture", "spotlessCheck")
    print("Spotless provisioning and formatting regression passed", flush=True)


if __name__ == "__main__":
    main()
