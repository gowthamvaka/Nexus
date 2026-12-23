from backend.app.security import PUBLIC_DEMO_TOKEN, PERMISSIONS, principal


def test_public_demo_is_opt_in(monkeypatch):
    monkeypatch.delenv("NEXUS_PUBLIC_DEMO", raising=False)
    monkeypatch.setenv("NEXUS_PUBLIC_DEMO", "false")

    # A disabled demo token must never grant access without a stored operator.
    class EmptyEngine:
        def connect(self):
            raise RuntimeError("normal authentication attempted")

    try:
        principal(EmptyEngine(), PUBLIC_DEMO_TOKEN, "private-admin", True)
    except RuntimeError:
        pass
    else:
        raise AssertionError("public token unexpectedly authorized")

    monkeypatch.setenv("NEXUS_PUBLIC_DEMO", "true")
    actor = principal(None, PUBLIC_DEMO_TOKEN, "private-admin", True)
    assert actor["role"] == "operator"
    assert actor["role"] not in PERMISSIONS["users"]
    assert actor["role"] not in PERMISSIONS["audit"]
