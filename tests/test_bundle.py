import io
import json
import zipfile

from conftest import make_service, requires_data
from proven.bundle import build_bundle, build_manifest
from proven.testing import ScriptedChat, plan, say, tool

pytestmark = requires_data


async def test_session_bundle_classifies_real_artifacts(settings):
    model = ScriptedChat(
        [
            plan(["统计客户数"]),
            say("", tool("run_python", code="print(len(Customer))", purpose="客户数")),
            say("", tool("record_finding", claim="共有 59 位客户", evidence="C1", value=59)),
            say("完成"),
            say("## 结论\n共有 59 位客户 [F1]。"),
        ]
    )
    service = make_service(settings, model)
    session = await service.create_session("business")
    try:
        await session.load_demo("chinook")
        run = service.start_run(session, "有多少客户？")
        await service.wait(run.id)
        assert run.status == "done"

        manifest, files = build_manifest(session, service.trace)
        assert manifest["total_files"] == len(files)
        assert set(manifest["categories"]) == {"inputs", "context", "changes", "artifacts", "logs"}
        assert "inputs/data/Invoice.csv" in files
        assert "context/plans.jsonl" in files
        assert f"changes/{run.id}.md" in files
        assert f"artifacts/reports/{run.id}.md" in files
        assert "artifacts/notebooks/session.ipynb" in files
        assert f"logs/runs/{run.id}.md" in files
        assert "logs/events.jsonl" in files

        payload = build_bundle(session, service.trace)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = set(archive.namelist())
            assert "manifest.json" in names
            assert "inputs/data/Customer.csv" in names
            assert f"changes/{run.id}.json" in names
            bundled_manifest = json.loads(archive.read("manifest.json"))
            assert bundled_manifest["session"]["id"] == session.id
    finally:
        await service.shutdown()


async def test_finance_inputs_are_resolved_by_dataset_id(settings):
    model = ScriptedChat([])
    service = make_service(settings, model)
    session = await service.create_session("finance")
    try:
        await session.load_demo("us_macro")
        manifest, files = build_manifest(session, service.trace)
        assert "inputs/data/us_macro_quarterly.csv" in files
        assert any(row["path"] == "inputs/data/us_macro_quarterly.csv" for row in manifest["categories"]["inputs"])
    finally:
        await service.shutdown()


async def test_manifest_only_does_not_load_input_contents(settings):
    model = ScriptedChat([])
    service = make_service(settings, model)
    session = await service.create_session("business")
    try:
        await session.load_demo("chinook")
        manifest, files = build_manifest(session, service.trace, include_content=False)
        assert files == {}
        assert manifest["total_files"] > 0
        assert manifest["total_bytes"] > 0
        assert all(row["size"] >= 0 for row in manifest["files"])
    finally:
        await service.shutdown()


async def test_bundle_api_endpoints(settings):
    from fastapi.testclient import TestClient
    from proven.api.app import create_app

    model = ScriptedChat(
        [
            plan(["统计"]),
            say("", tool("run_python", code="print(len(Customer))", purpose="客户数")),
            say("", tool("record_finding", claim="共有 59 位客户", evidence="C1")),
            say("完成"),
            say("共有 59 位客户 [F1]。"),
        ]
    )
    app = create_app(make_service(settings, model))
    with TestClient(app) as client:
        sid = client.post("/api/sessions", json={"pack": "business"}).json()["id"]
        client.post(f"/api/sessions/{sid}/datasets/chinook")
        rid = client.post(f"/api/sessions/{sid}/runs", json={"question": "客户数", "auto_approve": True}).json()["id"]
        with client.stream("GET", f"/api/runs/{rid}/events") as stream:
            list(stream.iter_lines())

        manifest = client.get(f"/api/sessions/{sid}/files")
        assert manifest.status_code == 200
        assert manifest.json()["total_files"] > 0
        bundle = client.get(f"/api/sessions/{sid}/bundle")
        assert bundle.status_code == 200
        assert bundle.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
            assert "manifest.json" in archive.namelist()
        assert client.get("/api/sessions/missing/files").status_code == 404
