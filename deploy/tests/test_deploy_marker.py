"""deploy/deploy.py is the deployer. Until it is written it is a docstring only: the marker of
the part `deploy`. Loading it here also puts it in the coverage report (deploy/.coveragerc)."""
import ast
import importlib.util
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1] / "deploy.py"


def test_the_deployer_file_loads_and_is_python_312():
    tree = ast.parse(DEPLOY.read_text(), feature_version=(3, 12))
    assert ast.get_docstring(tree)
    spec = importlib.util.spec_from_file_location("deployer", DEPLOY)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.__doc__
