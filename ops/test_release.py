"""Exercise release secret provisioning in an isolated disposable Compose project."""

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
from time import monotonic
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", required=True)
    parser.add_argument("--allow-disposable", action="store_true")
    parser.add_argument(
        "--verify-deployment",
        action="store_true",
        help="Exercise failed rollout and rollback",
    )
    parser.add_argument(
        "--verify-workload",
        action="store_true",
        help="Exercise synthetic capacity workload",
    )
    parser.add_argument(
        "--verify-retention",
        action="store_true",
        help="Exercise lifecycle timestamps and retention review",
    )
    parser.add_argument(
        "--age-dir", type=Path, help="Directory containing age and age-keygen"
    )
    args = parser.parse_args()
    if not args.allow_disposable:
        parser.error("this drill creates and removes a disposable Compose project")
    root = Path(__file__).resolve().parents[1]
    project = "nexus-drill-" + uuid4().hex
    with tempfile.TemporaryDirectory(prefix="nexus-drill-", dir=root) as temp:
        directory = Path(temp)
        password, app_password, bootstrap = (secrets.token_hex(32) for _ in range(3))
        values = {
            "postgres_password": password,
            "app_password": app_password,
            "database_url": f"postgresql://nexus_app:{app_password}@db/nexus",
            "migration_url": f"postgresql://postgres:{password}@db/nexus",
            "operator_token": bootstrap,
        }
        for name, value in values.items():
            (directory / name).write_text(value, encoding="utf-8")
        override = directory / "isolated.yml"
        override.write_text(
            "services:\n  api:\n    ports: !reset []\n"
            '    environment:\n      NEXUS_REQUIRE_TLS: "false"\n',
            encoding="utf-8",
        )
        env = {
            **os.environ,
            "NEXUS_SECRET_DIR": str(directory),
            "NEXUS_IMAGE": args.image,
            "NEXUS_AGENT_MODE": "policy",
            "TRUSTED_PROXY_IPS": "127.0.0.1",
        }
        base = [
            "docker",
            "compose",
            "-p",
            project,
            "-f",
            str(root / "docker-compose.yml"),
            "-f",
            str(root / "ops/compose.release.yml"),
            "-f",
            str(override),
        ]

        def run(command, source=None):
            result = subprocess.run(
                command,
                cwd=root,
                env=env,
                input=source,
                text=True,
                capture_output=True,
                check=False,
            )
            if result.returncode:
                error = result.stderr[-3000:]
                for value in values.values():
                    error = error.replace(value, "[redacted]")
                raise RuntimeError(error or "Compose drill failed")
            return result.stdout

        def api_script(source):
            return run(base + ["exec", "-T", "api", "python", "-"], source)

        try:
            run(
                base
                + [
                    "-f",
                    str(root / "ops/compose.bootstrap.yml"),
                    "up",
                    "-d",
                    "--pull",
                    "never",
                    "--wait",
                    "api",
                ]
            )
            bootstrap_base = base + ["-f", str(root / "ops/compose.bootstrap.yml")]
            run(bootstrap_base + ["stop", "api"])
            run(
                bootstrap_base
                + [
                    "run",
                    "--rm",
                    "--no-deps",
                    "migrate",
                    "alembic",
                    "-c",
                    "backend/alembic.ini",
                    "downgrade",
                    "010",
                ]
            )
            run(
                bootstrap_base
                + [
                    "run",
                    "--rm",
                    "--no-deps",
                    "migrate",
                    "alembic",
                    "-c",
                    "backend/alembic.ini",
                    "upgrade",
                    "head",
                ]
            )
            run(bootstrap_base + ["up", "-d", "--pull", "never", "--wait", "api"])
            result = api_script("""
import json, urllib.request, uuid
from pathlib import Path
token = Path('/run/secrets/operator_token').read_text().strip()
request = urllib.request.Request('http://127.0.0.1:8000/api/v1/operators',
    data=json.dumps({'name':'drill-admin','role':'administrator'}).encode(),
    headers={'Authorization':'Bearer '+token,'Content-Type':'application/json',
             'Idempotency-Key':uuid.uuid4().hex})
with urllib.request.urlopen(request, timeout=30) as response:
    print(response.read().decode())
""")
            admin_token = json.loads(result)["token"]
            values["drill_admin_token"] = admin_token
            run(
                base
                + ["up", "-d", "--pull", "never", "--wait", "--force-recreate", "api"]
            )
            verified = api_script(f"""
import json, urllib.request, urllib.error, os
assert 'DATABASE_URL' not in os.environ and 'OPERATOR_TOKEN' not in os.environ
def session(token):
    req = urllib.request.Request('http://127.0.0.1:8000/api/v1/session',
        headers={{'Authorization':'Bearer '+token}})
    with urllib.request.urlopen(req, timeout=10) as response:
        return json.load(response)
assert session({admin_token!r})['role'] == 'administrator'
try:
    session({bootstrap!r})
except urllib.error.HTTPError as error:
    assert error.code == 401
else:
    raise AssertionError('bootstrap credential still active')
print('release secret provisioning verified')
""")
            print(verified.strip() + "; index migration rollback and upgrade verified")
            if args.verify_workload:
                source = (root / "ops/capacity.py").read_text(encoding="utf-8")
                workload = api_script(
                    "import os, sys\n"
                    + f"os.environ['OPERATOR_TOKEN'] = {admin_token!r}\n"
                    + "sys.argv = ['capacity', 'http://127.0.0.1:8000/api/v1', '--allow-write',"
                    + "'--seconds', '6', '--operators', '2', '--burst-operators', '1',"
                    + "'--active-runs', '2', '--sockets', '2', '--step-interval', '1',"
                    + "'--shock-interval', '1', '--read-interval', '.5']\n"
                    + source
                )
                metrics = json.loads(workload)
                for operation in (
                    "scenario",
                    "create_run",
                    "start",
                    "dashboard",
                    "step",
                    "disruption",
                    "socket_connect",
                ):
                    if operation not in metrics or metrics[operation]["errors"]:
                        raise RuntimeError(f"Workload did not verify {operation}")
                print("synthetic capacity workload verified")
            if args.verify_retention:
                source = (root / "ops/retention.py").read_text(encoding="utf-8")
                checked = api_script(f"""
import json, urllib.request, uuid, types
from datetime import datetime, timedelta, timezone
from backend.app.config import setting
from backend.app.infrastructure import database
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
module = types.ModuleType('retention_review')
exec({source!r}, module.__dict__)
def post(path, body):
    req = urllib.request.Request('http://127.0.0.1:8000/api/v1/'+path,
        data=json.dumps(body).encode(), headers={{'Authorization':'Bearer '+{admin_token!r},
        'Content-Type':'application/json','Idempotency-Key':uuid.uuid4().hex}})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)
scenario = post('scenarios', {{'name':'Retention '+uuid.uuid4().hex}})
run = post('runs', {{'scenario_id':scenario['id']}})
post('runs/'+run['id']+'/start', {{}})
for i in range(6):
    post('runs/'+run['id']+'/step', {{}})
engine = database(setting('DATABASE_URL'))
with engine.connect() as conn:
    row = conn.execute(text('select created_at,completed_at from runs where id=:id'), {{'id':run['id']}}).one()
    assert row.created_at and row.completed_at >= row.created_at
try:
    with engine.begin() as conn:
        conn.execute(text('update runs set completed_at=null where id=:id'), {{'id':run['id']}})
except DBAPIError:
    pass
else:
    raise AssertionError('lifecycle timestamp was mutable')
now = datetime.now(timezone.utc) + timedelta(days=2)
policy = {{'approved_by':'test','approved_at':now.isoformat(),
    'completed_run_retention_days':1,'max_hold_review_hours':24}}
holds = {{'reviewed_by':'test','reviewed_at':now.isoformat(),'run_ids':[]}}
result = module.review(engine, policy, holds, now)
assert run['id'] in {{r['run_id'] for r in result['candidates_for_archive_review']}}
holds['run_ids'] = [run['id']]
result = module.review(engine, policy, holds, now)
assert run['id'] not in {{r['run_id'] for r in result['candidates_for_archive_review']}}
assert result['held_excluded'] >= 1 and not result['deletion_authorized']
engine.dispose()
print('retention lifecycle and hold review verified')
""")
                print(checked.strip())
            run(base + ["stop", "db"])
            started = monotonic()
            run(base + ["up", "-d", "--no-deps", "--pull", "never", "--wait", "db"])
            api_script(f"""
import json, urllib.request
req = urllib.request.Request('http://127.0.0.1:8000/api/v1/session',
    headers={{'Authorization': 'Bearer ' + {admin_token!r}}})
with urllib.request.urlopen(req, timeout=15) as response:
    assert json.load(response)['role'] == 'administrator'
""")
            print(
                f"API reconnected after database restart in {monotonic() - started:.2f}s"
            )
            if args.age_dir:
                seeded = api_script(f"""
import json, urllib.request, uuid
token = {admin_token!r}
def post(path, body):
    req = urllib.request.Request('http://127.0.0.1:8000/api/v1/'+path,
        data=json.dumps(body).encode(),
        headers={{'Authorization':'Bearer '+token,'Content-Type':'application/json',
                 'Idempotency-Key':uuid.uuid4().hex}})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)
scenario = post('scenarios', {{'name':'Recovery drill'}})
run = post('runs', {{'scenario_id':scenario['id']}})
post('runs/'+run['id']+'/start', {{}})
print(run['id'])
""").strip()
                from uuid import UUID

                UUID(seeded)
                drill_env = {
                    **env,
                    "PATH": str(args.age_dir.resolve())
                    + os.pathsep
                    + os.environ["PATH"],
                    "COMPOSE_PROJECT_NAME": project,
                    "COMPOSE_FILE": os.pathsep.join(
                        [
                            str(root / "docker-compose.yml"),
                            str(root / "ops/compose.release.yml"),
                            str(override),
                        ]
                    ),
                    "COMPOSE_PATH_SEPARATOR": os.pathsep,
                }

                def drill(command):
                    result = subprocess.run(
                        command, cwd=root, env=drill_env, text=True, capture_output=True
                    )
                    if result.returncode:
                        raise RuntimeError(
                            "Recovery drill failed: " + result.stderr[-1000:]
                        )
                    return result.stdout

                identity = directory / "drill-identity"
                keygen = args.age_dir.resolve() / (
                    "age-keygen.exe" if os.name == "nt" else "age-keygen"
                )
                drill([str(keygen), "-o", str(identity)])
                recipient = drill([str(keygen), "-y", str(identity)]).strip()
                started = monotonic()
                drill(
                    [
                        sys.executable,
                        "ops/database.py",
                        "backup",
                        str(directory),
                        "--recipient",
                        recipient,
                    ]
                )
                archives = list(directory.glob("nexus-*.dump.age"))
                assert len(archives) == 1
                restored = drill(
                    [
                        sys.executable,
                        "ops/database.py",
                        "restore",
                        str(archives[0]),
                        "--identity",
                        str(identity),
                    ]
                )
                match = re.search(
                    r"Restored into (nexus_restore_[0-9a-f]{12})", restored
                )
                if not match:
                    raise RuntimeError("Restored database name missing")
                restored_name = match.group(1)
                checked = api_script(f"""
from backend.app.config import setting
from backend.app.infrastructure import database
from sqlalchemy import text
from sqlalchemy.engine import make_url
url = make_url(setting('DATABASE_URL')).set(database={restored_name!r})
engine = database(url)
with engine.connect() as conn:
    assert conn.scalar(text("select count(*) from runs where id=:id"), {{'id':{seeded!r}}}) == 1
    assert conn.scalar(text("select count(*) from events where run_id=:id"), {{'id':{seeded!r}}}) > 0
engine.dispose()
print('restored run and ledger verified')
""")
                print(
                    checked.strip()
                    + f"; backup and restore {monotonic() - started:.2f}s"
                )
            # Rotate database credentials only inside this disposable project.
            run(base + ["stop", "api"])
            new_password, new_app_password = (secrets.token_hex(32) for _ in range(2))
            rotated = {
                "postgres_password": new_password,
                "app_password": new_app_password,
                "database_url": f"postgresql://nexus_app:{new_app_password}@db/nexus",
                "migration_url": f"postgresql://postgres:{new_password}@db/nexus",
            }
            values.update({"new_" + k: v for k, v in rotated.items()})
            run(
                base
                + [
                    "exec",
                    "-T",
                    "db",
                    "psql",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-U",
                    "postgres",
                    "-d",
                    "nexus",
                ],
                f"ALTER ROLE nexus_app PASSWORD '{new_app_password}';\n"
                f"ALTER ROLE postgres PASSWORD '{new_password}';\n",
            )
            for name, value in rotated.items():
                (directory / name).write_text(value, encoding="utf-8")
            run(
                base
                + [
                    "run",
                    "--rm",
                    "--no-deps",
                    "migrate",
                    "alembic",
                    "-c",
                    "backend/alembic.ini",
                    "upgrade",
                    "head",
                ]
            )
            run(
                base
                + [
                    "up",
                    "-d",
                    "--no-deps",
                    "--pull",
                    "never",
                    "--force-recreate",
                    "--wait",
                    "api",
                ]
            )
            api_script(f"""
import psycopg2, json, urllib.request
for user, old in [('nexus_app', {app_password!r}), ('postgres', {password!r})]:
    try:
        psycopg2.connect(host='db', dbname='nexus', user=user, password=old, connect_timeout=5)
    except psycopg2.OperationalError:
        pass
    else:
        raise AssertionError('old database credential still accepted')
req = urllib.request.Request('http://127.0.0.1:8000/api/v1/session',
    headers={{'Authorization': 'Bearer ' + {admin_token!r}}})
with urllib.request.urlopen(req, timeout=15) as response:
    assert json.load(response)['role'] == 'administrator'
""")
            print("database credential rotation and revocation verified")
            if args.verify_deployment:
                # The broken image changes only the default API command.
                base_tag = "nexus-drill-base:" + uuid4().hex
                bad_tag = "nexus-drill-broken:" + uuid4().hex
                build_dir = directory / "broken-image"
                build_dir.mkdir()
                (build_dir / "Dockerfile").write_text(
                    f'FROM {base_tag}\nCMD ["python", "-c", "raise SystemExit(1)"]\n',
                    encoding="utf-8",
                )
                try:
                    run(["docker", "image", "tag", args.image, base_tag])
                    run(
                        [
                            "docker",
                            "build",
                            "--pull=false",
                            "--tag",
                            bad_tag,
                            str(build_dir),
                        ]
                    )
                    bad_id = run(
                        ["docker", "image", "inspect", "--format", "{{.Id}}", bad_tag]
                    ).strip()
                    command = [
                        sys.executable,
                        "ops/deploy.py",
                        "--image",
                        bad_id,
                        "--project-name",
                        project,
                    ]
                    for file in (
                        root / "docker-compose.yml",
                        root / "ops/compose.release.yml",
                        override,
                    ):
                        command += ["--compose-file", str(file)]
                    result = subprocess.run(
                        command, cwd=root, env=env, text=True, capture_output=True
                    )
                    if (
                        result.returncode == 0
                        or "previous image restored" not in result.stderr
                    ):
                        raise RuntimeError(
                            "Failed rollout did not restore the previous image: "
                            + result.stderr[-1500:]
                        )
                    api_script(f"""
import json, urllib.request
req = urllib.request.Request('http://127.0.0.1:8000/api/v1/session',
    headers={{'Authorization': 'Bearer ' + {admin_token!r}}})
with urllib.request.urlopen(req, timeout=15) as response:
    assert json.load(response)['role'] == 'administrator'
""")
                    print("failed rollout and compatible image rollback verified")
                finally:
                    subprocess.run(
                        ["docker", "image", "rm", bad_tag, base_tag],
                        env=env,
                        capture_output=True,
                        check=False,
                    )
        finally:
            # The unique project owns only the containers and volume created above.
            assert project.startswith("nexus-drill-") and len(project) == 44
            run(base + ["down", "--volumes", "--remove-orphans"])


if __name__ == "__main__":
    main()
