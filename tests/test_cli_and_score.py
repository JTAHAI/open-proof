import json

import pytest

from open_proof.cli import main
from open_proof.sanitize import scan
from open_proof.score import scorecard, wilson_interval

pytest.importorskip("langgraph")


def test_wilson_interval_bounds():
    lo, hi = wilson_interval(5, 5)
    assert 0.0 <= lo < hi <= 1.0
    assert wilson_interval(0, 0) == (0.0, 0.0)


def test_cli_run_validate_score(tmp_path, capsys):
    rc = main(["run", "--benchmark", "OP-001", "--adapter",
               "adapters.langgraph_reference:LangGraphReferenceAdapter", "--seeds", "2", "--out", str(tmp_path)])
    assert rc == 0
    bundles = sorted(tmp_path.rglob("bundle.json"))
    assert len(bundles) == 2
    assert main(["validate", *map(str, bundles)]) == 0
    capsys.readouterr()
    assert main(["score", str(tmp_path)]) == 0
    card = json.loads(capsys.readouterr().out)
    t = card["tracks"]["deterministic_arbitration"]
    assert t["runs"] == 2 and t["label"] == "unverified" and t["first_party_only"] == 2


def test_score_ignores_copied_bundles(tmp_path):
    import shutil
    main(["run", "--benchmark", "OP-001", "--adapter",
          "adapters.langgraph_reference:LangGraphReferenceAdapter", "--seeds", "1", "--out", str(tmp_path / "runs")])
    src = next((tmp_path / "runs").iterdir())
    for i in range(4):
        shutil.copytree(src, tmp_path / "runs" / f"copy{i}")
    card = scorecard(tmp_path / "runs")
    assert card["tracks"]["deterministic_arbitration"]["runs"] == 1
    assert len(card["duplicate_bundles_ignored"]) == 4


def test_validate_accepts_a_folder(tmp_path):
    main(["run", "--benchmark", "OP-004", "--adapter",
          "adapters.langgraph_reference:LangGraphReferenceAdapter", "--seeds", "1", "--out", str(tmp_path)])
    assert main(["validate", str(tmp_path)]) == 0


def test_score_lists_tampered_bundle_as_invalid(tmp_path):
    main(["run", "--benchmark", "OP-001", "--adapter",
          "adapters.langgraph_reference:LangGraphReferenceAdapter", "--seeds", "1", "--out", str(tmp_path)])
    b = next(tmp_path.rglob("bundle.json"))
    data = json.loads(b.read_text())
    data["claim_vs_verification"]["system_claimed_status"] = "failed"
    b.write_text(json.dumps(data))
    card = scorecard(tmp_path)
    assert card["tracks"] == {} and len(card["invalid_bundles"]) == 1


def test_scanner_finds_planted_secret(tmp_path):
    (tmp_path / "leak.py").write_text('KEY = "' + "AKIA" + "ABCDEFGHIJKLMNOP" + '"\n')  # built at runtime
    pats = tmp_path / "p.txt"
    pats.write_text("AKIA[0-9A-Z]{16}\nmy-private-name\n")
    (tmp_path / "doc.md").write_text("mentions My-Private-Name here\n")
    hits = scan(tmp_path, pattern_files=(pats,))
    assert {h.path for h in hits} == {"leak.py", "doc.md"}


def test_repository_has_no_committed_pattern_hits():
    from open_proof.sanitize import COMMITTED
    assert scan(pattern_files=(COMMITTED,)) == []


def test_signed_runs_with_a_trusted_key_are_labelled_signed(tmp_path):
    pytest.importorskip("cryptography")
    from open_proof.signing import generate_keypair
    pub = generate_keypair(tmp_path / "k.key")
    (tmp_path / "keys.txt").write_text(pub + "\n")
    main(["run", "--benchmark", "OP-001", "--adapter", "adapters.langgraph_reference:LangGraphReferenceAdapter",
          "--seeds", "1", "--out", str(tmp_path / "runs"), "--sign", str(tmp_path / "k.key")])
    card = scorecard(tmp_path / "runs", trusted_keys=[pub])
    t = card["tracks"]["deterministic_arbitration"]
    assert t["label"] == "signed-first-party" and t["complete_release_seed_set"] is False
    assert t["missing_release_seeds"] == list(range(1, 10))
