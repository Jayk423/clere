from fastapi.testclient import TestClient

from app.main import app, store
from app.schemas import WidgetConfig


def test_kiosk_v2_bundle_structure_and_secret_scrubbing(tmp_path, monkeypatch):
    cfg_path = tmp_path / "config.json"
    monkeypatch.setattr(store, "path", cfg_path)
    cfg = store.load()
    # Inject a widget with a secret setting key to verify scrubbing
    page = cfg.tablet_pages[0]
    page.widgets.append(
        WidgetConfig(
            id="w-secret-test",
            type="calendar",
            title="Test Cal",
            x=0,
            y=0,
            w=6,
            h=6,
            settings={
                "ical_url": "https://private.example.com/secret.ics",
                "api_key": "super-secret-key",
                "max_events": 5,
            },
        )
    )
    store.save(cfg)

    client = TestClient(app)
    res = client.get("/api/kiosk/v2/bundle?mock=true")
    assert res.status_code == 200
    body = res.json()
    assert body["schema_version"] == 2
    assert isinstance(body["config_ver"], str) and len(body["config_ver"]) == 16
    assert body["pages"]
    first_page = body["pages"][0]
    assert "background" in first_page
    assert "status_bar" in first_page

    cal_w = next(w for w in first_page["widgets"] if w["id"] == "w-secret-test")
    assert cal_w["rect_pct"]["w"] > 0
    assert cal_w["rect_pct"]["h"] > 0
    assert "ical_url" not in cal_w["settings"]
    assert "api_key" not in cal_w["settings"]
    assert cal_w["settings"]["max_events"] == 5


def test_kiosk_v2_single_widget_fallback_html(tmp_path, monkeypatch):
    cfg_path = tmp_path / "config.json"
    monkeypatch.setattr(store, "path", cfg_path)
    cfg = store.load()
    page = cfg.tablet_pages[0]
    widget = page.widgets[0]
    store.save(cfg)

    client = TestClient(app)
    r_ok = client.get(f"/api/kiosk/v2/widget/{page.id}/{widget.id}.html?mock=true")
    assert r_ok.status_code == 200
    assert "<html" in r_ok.text.lower()

    r_404 = client.get(f"/api/kiosk/v2/widget/{page.id}/does-not-exist.html?mock=true")
    assert r_404.status_code == 404
