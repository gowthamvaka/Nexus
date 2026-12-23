from sqlalchemy import text


def test_legacy_messages_are_labelled_without_inventing_evidence(service, run):
    run_id = run.rsplit("/", 1)[1]
    with service.app.state.engine.begin() as conn:
        nid = conn.execute(
            text("""insert into negotiations(run_id,version,code,buyer,seller,status)
                    values(:run,1,'legacy-fixture','M1','S1','REJECTED') returning id"""),
            {"run": run_id},
        ).scalar_one()
        conn.execute(
            text("""insert into messages(negotiation_id,seq,sender,recipient,type,tick)
                    values(:nid,1,'S1','M1','REJECT',0)"""),
            {"nid": nid},
        )
    response = service.get(f"/api/v1/negotiations/{nid}/messages")
    assert response.status_code == 200
    assert response.json()[0]["decision"] == {"source": "LEGACY_UNKNOWN"}
