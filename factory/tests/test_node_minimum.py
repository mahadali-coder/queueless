"""Issue #411: the Node.js minimum is what the locked frontend packages need, and a Node.js
from Homebrew or nvm gets advice that fits it."""
import json
import re
from pathlib import Path

import pytest
import yaml

import doctor
import install_tools
from tools import Tool, load_tools, parse_version, version_ok

ROOT = Path(__file__).resolve().parents[2]


def node_tool() -> Tool:
    return next(t for t in load_tools(ROOT / "factory/tools.yaml") if t.name == "node")


def ok(version: str, spec: str) -> bool:
    return version_ok(parse_version(version), spec, "range")


def locked_engines() -> list[str]:
    """Every `engines.node` of the lock file, of the packages that can be installed on Linux
    or macOS, on x64 or arm64 (a Windows or ia32 binary package is never installed there)."""
    lock = yaml.safe_load((ROOT / "frontend/pnpm-lock.yaml").read_text(encoding="utf-8"))
    found = []
    for package in lock["packages"].values():
        node = (package.get("engines") or {}).get("node")
        systems, cpus = package.get("os"), package.get("cpu")
        if node is None or (systems and not {"linux", "darwin"} & set(systems)) or \
                (cpus and not {"x64", "arm64"} & set(cpus)):
            continue
        found.append(str(node))
    return found


def test_the_range_rule_reads_the_forms_of_the_lock_file():
    assert ok("22.19.0", ">=22.19.0") and not ok("22.12.0", ">=22.19.0")
    assert ok("22.19.0", "^14.18.0 || >=16.0.0") and ok("22.1.0", "20 || >=22")
    assert not ok("21.0.0", "20 || >=22") and ok("22.0.0", ">= 0.4")
    assert ok("22.0.0", ">=v12.22.7") and ok("1.2.9", "~1.2.3") and not ok("1.3.0", "~1.2.3")
    assert ok("24.9.0", "<25") and not ok("25.0.0", "<25")


def test_a_short_form_whose_npm_meaning_differs_is_not_guessed():
    """Review M1: `~22` (npm: any 22), `<=24` (npm: <25), `>24` (npm: >=25) are refused
    as ranges, so a lock file that starts using them fails the test instead of passing."""
    from tools import range_words
    for spec in ("~22", "<=24", ">24", "~22.1", ">24.1", "^22.0.0 || >24"):
        assert range_words(spec) is None, spec
        assert not ok("24.5.0", spec) and not ok("22.5.0", spec)
    assert range_words("~22.1.0") and range_words(">24.1.2") and range_words("<=24.0.0")
    assert ok("20.1.0", "20") and not ok("21.0.0", "20") and ok("20.1.0", ">=20 <21")


def test_node_23_and_an_old_22_are_refused_22_19_and_24_are_accepted():
    """The reporter's Node 23.5 meets undici's >=22.19.0 but lacks createZstdDecompress."""
    spec = node_tool().version
    assert node_tool().version_rule == "range"
    for refused in ("23.5.0", "22.18.0", "22.12.0", "22.22.1", "24.14.0", "25.0.0", "27.0.0",
                    "27.3.1", "28.0.0", "21.7.0", "20.19.0"):
        assert not ok(refused, spec), refused
    for accepted in ("22.22.2", "22.23.3", "24.15.0", "26.0.0", "26.1.0"):
        assert ok(accepted, spec), accepted


@pytest.mark.project_values
def test_every_node_the_factory_accepts_meets_every_locked_frontend_package():
    spec = node_tool().version
    engines = sorted(set(locked_engines()))
    assert len(engines) > 20                        # the lock file was read
    for major in range(18, 31):
        for minor in range(0, 31):
            version = f"{major}.{minor}.0"
            if ok(version, spec):
                too_low = [need for need in engines if not ok(version, need)]
                assert too_low == [], f"Node {version} is accepted, but these need: {too_low}"
    # The exact lower bound of each line it accepts (review M2): 22.22.2, 24.15.0, 26.0.0.
    bounds = re.findall(r"\^(\d+\.\d+\.\d+)", spec)
    assert len(bounds) == 3
    for version in bounds:
        assert ok(version, spec)
        assert [need for need in engines if not ok(version, need)] == [], version


@pytest.mark.project_values
def test_the_frontend_says_the_same_range_and_the_install_line_is_an_exact_accepted_node():
    """Issue #412: make setup (and so CI) installs one exact Node.js, which the range accepts;
    a machine with another accepted Node.js (22, 24) keeps it."""
    tool = node_tool()
    engines = json.loads((ROOT / "frontend/package.json").read_text())["engines"]["node"]
    assert engines == tool.version
    for line in tool.install.values():
        version = re.fullmatch(r"pnpm env use --global (\d+\.\d+\.\d+)", line).group(1)
        assert ok(version, tool.version), version
        assert doctor.install_version(tool) == version
        assert doctor.install_line(tool) == version.split(".")[0]


@pytest.mark.project_values
def test_a_node_version_file_names_a_node_the_range_accepts():
    """A project may add .nvmrc or .node-version (review M2): it must name an accepted line."""
    spec = node_tool().version
    lines = re.findall(r"\^(\d+)\.", spec)
    for path in [ROOT / name for name in (".nvmrc", ".node-version", "frontend/.nvmrc",
                                          "frontend/.node-version")]:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8").strip().lstrip("v")
        good = ok(text, spec) if text.count(".") == 2 else text.split(".")[0] in lines
        assert good, f"{path.name} says {text}; factory/tools.yaml accepts {spec}"


def test_the_docker_image_runs_an_exact_node_the_factory_accepts():
    tools = {t.name: t for t in load_tools(ROOT / "factory/tools.yaml")}
    image = re.search(r"--format (\S+)", tools["node-image"].verify).group(1)
    assert ok(image, tools["node"].version)
    assert re.fullmatch(r"\d+\.\d+\.\d+", image), image


@pytest.mark.starter_only
def test_the_starter_image_runs_the_node_make_setup_installs():
    """Issue #412: the starter's image is the Node.js that is installed and tested."""
    tools = {t.name: t for t in load_tools(ROOT / "factory/tools.yaml")}
    image = re.search(r"--format (\S+)", tools["node-image"].verify).group(1)
    assert image == doctor.install_version(tools["node"])
    assert image.split(".")[0] == tools["node-image"].version
    for line in tools["node-image"].install.values():
        assert line.startswith(f"docker pull node:{tools['node-image'].version}-slim@sha256:")


def test_the_install_line_falls_back_to_the_first_line_of_the_range():
    tool = Tool(**{**node_tool().__dict__, "install": {"linux": "true", "macos": "true"}})
    assert doctor.install_line(tool) == "22" and doctor.install_version(tool) == "22"
    plain = Tool(**{**node_tool().__dict__, "install": {"linux": "pnpm env use --global 26",
                                                        "macos": "pnpm env use --global 26"}})
    assert doctor.install_line(plain) == "26" and doctor.install_version(plain) == "26"


# --- a Node.js from Homebrew or nvm ----------------------------------------------------------

def put(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\necho v23.5.0\n")
    path.chmod(0o755)
    return path


@pytest.mark.parametrize("where, words", [
    ("opt/homebrew/Cellar/node/23.5.0/bin/node", "brew upgrade node"),
    ("home/.nvm/versions/node/v23.5.0/bin/node", "nvm install 26 && nvm alias default 26"),
    ("usr/local/bin/node", "the way you installed it"),
])
def test_an_old_node_found_elsewhere_gets_advice_for_where_it_is(tmp_path, where, words):
    node = put(tmp_path / where)
    environ = {"PATH": str(node.parent), "PNPM_HOME": str(tmp_path / "pnpm")}
    advice = doctor.node_elsewhere(node_tool(), environ)
    assert advice is not None and words in advice and str(node) in advice
    assert f"pnpm env use --global {doctor.install_version(node_tool())}" in advice
    assert str(tmp_path / "pnpm") in advice
    # Homebrew has no node@26 (review I1): its formula `node` is the newest line, so the
    # advice says to check the version it gave.
    assert "node@" not in advice


def test_the_node_of_make_setup_or_another_tool_gets_no_such_advice(tmp_path):
    node = put(tmp_path / "pnpm/nodejs/22.12.0/bin/node")
    environ = {"PATH": str(node.parent), "PNPM_HOME": str(tmp_path / "pnpm")}
    assert doctor.node_elsewhere(node_tool(), environ) is None
    assert doctor.node_elsewhere(Tool(**{**node_tool().__dict__, "name": "pnpm"}),
                                 {"PATH": str(put(tmp_path / "x/node").parent)}) is None


def test_make_doctor_and_make_setup_name_the_homebrew_node(tmp_path, monkeypatch):
    node = put(tmp_path / "opt/homebrew/Cellar/node/22.12.0/bin/node")
    monkeypatch.setenv("PATH", f"{node.parent}:/usr/bin:/bin")
    monkeypatch.setenv("PNPM_HOME", str(tmp_path / "pnpm"))
    # The install line fails before pnpm runs; its line (26) is the one advised.
    fails = "false && pnpm env use --global 26.13.1"
    tool = Tool(**{**node_tool().__dict__, "verify": f"'{node}' --version",
                   "install": {"linux": fails, "macos": fails}})
    result = doctor.check_tool(tool, "macos", tmp_path)
    assert result.state == "wrong" and "brew upgrade node" in result.action
    assert "node --version shows v26" in result.action
    lines: list[str] = []
    code = install_tools.run_setup([tool], "macos", tmp_path, ci=False, ask=lambda q: "y",
                                   out=lines.append)
    assert code == 1 and any(line.startswith("FAILED    node") for line in lines)
    assert any("brew upgrade node" in line for line in lines)


def test_a_pnpm_that_cannot_install_node_names_the_line_make_setup_installs(tmp_path,
                                                                           monkeypatch):
    where = tmp_path / "system-bin"
    where.mkdir()
    (where / "pnpm").write_text("#!/bin/sh\n")
    (where / "pnpm").chmod(0o755)
    monkeypatch.setenv("PNPM_HOME", str(tmp_path / "own-pnpm"))
    monkeypatch.setenv("PATH", f"{where}:/usr/bin:/bin")
    advice = doctor.node_by_hand(node_tool())
    assert advice is not None and "Install Node.js 26 (^22.22.2 || ^24.15.0 || ^26.0.0)" in advice



def test_a_range_that_is_not_one_stops_the_tool_list(tmp_path):
    from tools import ToolsListError
    entry = ("- name: demo\n  kind: cli\n  version: \"newest please\"\n  version_rule: range\n"
             "  purpose: A demo tool\n  added_in_phase: 1\n  source: \"https://example.org\"\n"
             "  verify: \"demo --version\"\n  licence: MIT\n  install:\n"
             "    linux: \"true\"\n    macos: \"true\"\n")
    (tmp_path / "tools.yaml").write_text(entry, encoding="utf-8")
    with pytest.raises(ToolsListError, match="not a range"):
        load_tools(tmp_path / "tools.yaml")


# --- Node.js 25 and later load libatomic.so.1 on Linux (issue #412) ---------------------------

def libatomic() -> Tool:
    return next(t for t in load_tools(ROOT / "factory/tools.yaml") if t.name == "libatomic")


def test_libatomic_is_a_system_library_the_installer_puts_in_before_node():
    """An empty Ubuntu 24.04 lacks libatomic1, and Node 26 then stops with `error while loading
    shared libraries: libatomic.so.1`. ./install.sh installs it in its first step, with git."""
    tools = load_tools(ROOT / "factory/tools.yaml")
    names = [t.name for t in tools]
    tool = libatomic()
    assert names.index("libatomic") < names.index("node")
    assert tool.kind == "library" and tool.base and tool.needed == "all"
    assert tool.sudo_install == {"linux": ("apt-get update", "apt-get install -y libatomic1")}
    assert tool.install["linux"] == "sudo apt-get install -y libatomic1"


LDCONFIG_FOUND = ("\tlibatomic.so.1 (libc6,x86-64) => /usr/lib/libatomic.so.1\n"
                  "\tlibc.so.6 (libc6,x86-64) => /usr/lib/libc.so.6")
LDCONFIG_OTHER = "\tlibatomic.so.1.2.0 (libc6,x86-64) => /x\n\tlibc.so.6 (libc6,x86-64) => /y"


@pytest.mark.parametrize("system, files, ldconfig, found", [
    ("Linux", ["usr/lib/x86_64-linux-gnu/libatomic.so.1"], None, True),
    ("Linux", ["lib/aarch64-linux-gnu/libatomic.so.1"], None, True),
    ("Linux", ["usr/lib64/libatomic.so.1"], None, True),
    ("Linux", ["usr/lib/libatomic.so.1"], None, True),        # Arch, Void (review I3)
    ("Linux", ["lib/libatomic.so.1"], None, True),            # Alpine
    ("Linux", ["usr/lib/x86_64-linux-gnu/libstdc++.so.6"], None, False),
    ("Linux", [], LDCONFIG_FOUND, True),                      # ldconfig's cache first
    ("Linux", [], LDCONFIG_OTHER, False),
    ("Linux", ["usr/lib/libatomic.so.1"], LDCONFIG_OTHER, True),
    ("Darwin", [], None, True),
])
def test_the_libatomic_check_looks_for_the_file_and_passes_on_macos(tmp_path, system, files,
                                                                    ldconfig, found):
    for name in files:
        put(tmp_path / name)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uname").write_text(f"#!/bin/sh\necho {system}\n")
    (bin_dir / "uname").chmod(0o755)
    # A stand-in ldconfig: it lists the cache, or fails as on musl, where -p is unknown.
    (bin_dir / "ldconfig").write_text(
        f"#!/bin/sh\nprintf '%s\\n' '{ldconfig}'\n" if ldconfig else "#!/bin/sh\nexit 1\n")
    (bin_dir / "ldconfig").chmod(0o755)
    # The check names its folders from / ; here they start at a stand-in root.
    command = libatomic().verify.replace(" /", f" {tmp_path}/")
    import subprocess
    done = subprocess.run(["sh", "-c", command], capture_output=True, text=True,
                          env={"PATH": f"{bin_dir}:/usr/bin:/bin"})
    assert (done.returncode == 0) is found, done
    if found:
        assert parse_version(done.stdout) == (1, 0)


@pytest.mark.parametrize("managers, words", [
    (["apt-get"], "sudo apt-get install -y libatomic1"),
    (["dnf"], "sudo dnf install -y libatomic"),
    (["zypper"], "sudo zypper install -y libatomic1"),
    (["pacman"], "sudo pacman -S --needed gcc-libs"),
    (["apk"], "sudo apk add libatomic"),
    (["dnf", "apt-get"], "sudo apt-get install -y libatomic1"),
    ([], "sudo apt-get install -y libatomic1"),
])
def test_the_libatomic_advice_fits_the_package_manager_of_this_machine(tmp_path, monkeypatch,
                                                                       managers, words):
    """Review I3: the line a person is shown names the package manager this Linux has."""
    for name in managers:
        program = tmp_path / name
        program.write_text("#!/bin/sh\n")
        program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert doctor.person_install(libatomic(), "linux") == words
    assert doctor.person_install(libatomic(), "macos") == libatomic().install["macos"]
    assert doctor.person_install(node_tool(), "linux") == node_tool().install["linux"]


def test_a_missing_libatomic_names_that_line_in_doctor_setup_and_the_installer(tmp_path,
                                                                              monkeypatch):
    program = tmp_path / "bin" / "dnf"
    program.parent.mkdir()
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    import shutil
    (program.parent / "git").symlink_to(shutil.which("git"))   # make setup sets the hooks
    monkeypatch.setenv("PATH", str(program.parent))      # dnf, and no apt-get
    tool = Tool(**{**libatomic().__dict__, "verify": "exit 1"})
    result = doctor.check_tool(tool, "linux", tmp_path)
    assert result.state == "missing" and "sudo dnf install -y libatomic" in result.action
    lines: list[str] = []
    install_tools.run_setup([tool], "linux", tmp_path, ci=False, out=lines.append)
    assert any("sudo dnf install -y libatomic" in line for line in lines)
    import system_tools
    lines = []
    system_tools.install([tool], "linux", tmp_path, ci=False, no_sudo=False, as_root=False,
                         has_apt=False, confirm=lambda q: False, run=lambda argv: 0,
                         out=lines.append)
    assert any("sudo dnf install -y libatomic" in line for line in lines)


def test_the_upgrade_guide_gives_an_upgraded_project_the_libatomic1_line():
    """Review I2: the workflows of an upgraded project come as .new files, so the guide says
    which line to take, or CI stops at MISSING libatomic."""
    text = (ROOT / "docs/guides/upgrade.md").read_text(encoding="utf-8")
    template = (ROOT / "factory/install-templates/factory-check.yml").read_text(encoding="utf-8")
    line = next(row.strip() for row in template.splitlines() if "apt-get install" in row)
    assert line.endswith(" libatomic1") and line in text
    assert "MISSING libatomic" in text and "`.new`" in text
