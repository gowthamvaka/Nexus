def test_mock_provider_evidence_and_replanning(service, run, monkeypatch):
    monkeypatch.setenv("NEXUS_AGENT_MODE", "live")
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "mock")
    started = service.post(run + "/start")
    assert started.status_code == 200, started.text
    threads = service.get(run + "/negotiations").json()
    assert threads
    messages = []
    for thread in threads:
        messages.extend(
            service.get("/api/v1/negotiations/" + thread["id"] + "/messages").json()
        )
    decisions = [m["decision"] for m in messages if m["sender"] != "SYSTEM"]
    assert decisions and all(d["source"] == "MOCK" for d in decisions)
    assert all(d["validation"] == "VALID" and not d["fallback"] for d in decisions)
    assert all("private_memory" not in str(d) for d in decisions)
    changed = service.post(
        run + "/disruptions",
        json={
            "type": "SUPPLY_CUT",
            "target": {"agent": "S1", "product": "CHIP"},
            "new_value": 60,
            "expected_version": 1,
        },
    )
    assert changed.status_code == 202, changed.text
    updated = service.get(run + "/negotiations?version=2").json()
    assert updated
    second = [
        m["decision"]
        for thread in updated
        for m in service.get(
            "/api/v1/negotiations/" + thread["id"] + "/messages"
        ).json()
        if m["sender"] != "SYSTEM"
    ]
    assert second
    assert all("SUPPLY_CUT" in d["context"]["disruption_types"] for d in second)
