#!/usr/bin/env python3
"""End-to-end tests against a fake AWS.

Every credential scenario runs through both botocore and envfuse, and both must pick the same
access key. The fake checks each SigV4 signature with botocore's signer and each DPoP proof.

    pip install -r test/requirements.txt
    blood build envfuse.main -o ./envfuse && python3 test/e2e.py
"""
import base64, datetime, hashlib, io, json, os, platform, re, stat, subprocess, sys, tarfile, tempfile, threading, time, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from jsonschema import Draft7Validator

WINDOWS = sys.platform == "win32"
EXE = ".exe" if WINDOWS else ""
BIN = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "envfuse").removesuffix(EXE) + EXE
KEY = ec.generate_private_key(ec.SECP256R1())
PARAMS = {f"/app/dev/P{i}": f"value-{i}" for i in range(25)}
PARAMS |= {"/app/dev/DATABASE_URL": "db", "shared-api-key": "shared", "/app/dev/SIGNING_KEY": "sign", "/app/dev/DEBUG_TOKEN": "dbg"}
PARAMS["/app/dev/PLAIN"] = "plain-value"
PARAMS["/app/dev/TRICKY"] = "line1\nline2\t\"q\" $HOME é = {x}"
# For envFrom, with more in the levels above and below /many/dev.
PARAMS |= {f"/many/dev/M{i}": f"many-{i}" for i in range(23)} | {"/many/TOO_HIGH": "no", "/many/dev/deep/TOO_LOW": "no", "/many/developer/OTHER": "no"}
PARAMS |= {"/one/A": "one-a", "/one/B": "one-b", "/one/PLAIN": "one-plain", "/one/LIST": "one,list", "/two/B": "two-b", "/two/C": "two-c", "/odd/api-key": "odd"}
PARAMS["/shared/dev/REGION_NAME"] = "home"
PLAIN_TYPES = {"/one/PLAIN": "String", "/one/LIST": "StringList"}
# What DescribeParameters knows of the parameters that `set` updates.
KEPT = {
    "/app/dev/CUSTOM": {"Type": "SecureString", "KeyId": "alias/mine", "DataType": "text", "Tier": "Advanced", "Version": 7},
    "/app/dev/PLAIN": {"Type": "String", "DataType": "text", "Tier": "Standard", "Version": 7},
}
DB = {"username": "admin", "password": "p@ss \"q\" é", "port": 5432, "tls": True, "none": None}
SECRETS = {"app/dev/token": "plain-token", "app/dev/db": json.dumps(DB), "app/dev/tls-key": "line1\nline2\n"}
SECRET_ARN = "arn:aws:secretsmanager:us-east-1:123456789012:secret:partner-a1b2c3"
SECRETS[SECRET_ARN] = '{"token":"by-arn"}'
log, problems, flaky, puts = [], [], {}, []


def now(delta=0):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=delta)).strftime("%Y-%m-%dT%H:%M:%SZ")


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def creds_json(key, token="Token"):
    return {"Code": "Success", "AccessKeyId": key, "SecretAccessKey": "secret-" + key, token: "token-" + key, "Expiration": now(3600)}


class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, status, body, kind="application/json"):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def signer(self, body, service):
        """The access key, once the signature checks out."""
        auth = self.headers.get("Authorization", "")
        m = re.match(r"AWS4-HMAC-SHA256 Credential=([^/]+)/(\d+)/([^/]+)/([^/]+)/aws4_request, SignedHeaders=([^,]+), Signature=(\w+)$", auth)
        if not m:
            problems.append(f"unsigned {service} request: {auth!r}")
            return None
        key, _, region, svc, names, sig = m.groups()
        token = self.headers.get("X-Amz-Security-Token")
        req = AWSRequest("POST", f"http://{self.headers['Host']}{self.path}", data=body)
        for n in names.split(";"):
            if n != "host":
                req.headers[n] = self.headers[n]
        a = SigV4Auth(Credentials(key, "secret-" + key, token), service, region)
        req.context["timestamp"] = self.headers["X-Amz-Date"]
        want = a.signature(a.string_to_sign(req, a.canonical_request(req)), req)
        if want != sig or svc != service:
            problems.append(f"bad signature on {service} by {key}")
        if token and "x-amz-security-token" not in names:
            problems.append("session token was not signed")
        return key

    def do_PUT(self):
        log.append("imds-token")
        if self.path != "/latest/api/token" or not self.headers.get("x-aws-ec2-metadata-token-ttl-seconds"):
            return self.reply(400, "")
        self.reply(200, "imds-session", "text/plain")

    def release(self, path):
        """GitHub's release pages, with a shell script standing in for the next version."""
        log.append(f"release:{path}")
        if path == "/latest":
            self.send_response(302)
            self.send_header("Location", f"{URL}{RELEASES}/tag/v{latest[0]}" if latest[0] else f"{URL}{RELEASES}")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        name = path.rsplit("/", 1)[1]
        if path.startswith(f"/download/v{latest[0]}/") and name in ASSETS:
            self.send_response(200)
            self.send_header("Content-Length", str(len(ASSETS[name])))
            self.end_headers()
            return self.wfile.write(ASSETS[name])
        self.reply(404, {})

    def do_GET(self):
        u = urlparse(self.path)
        if u.path.startswith(RELEASES):
            return self.release(u.path[len(RELEASES):])
        if u.path.startswith("/latest/meta-data/iam/security-credentials/"):
            if self.headers.get("x-aws-ec2-metadata-token") != "imds-session":
                return self.reply(401, "")
            role = u.path.rsplit("/", 1)[1]
            return self.reply(200, creds_json("IMDS") if role else "my-role", "text/plain")
        if u.path == "/container":
            if self.headers.get("Authorization") != "container-secret":
                return self.reply(403, {})
            return self.reply(200, creds_json("CONTAINER"))
        if u.path == "/federation/credentials":
            q, tok = parse_qs(u.query), self.headers.get("x-amz-sso_bearer_token")
            log.append(f"sso:{tok}")
            if tok not in ("sso-good", "sso-fresh"):
                return self.reply(401, {"message": "Session token not found or invalid", "__type": "UnauthorizedException"})
            key = "SSO-" + q["role_name"][0].replace(" ", "_") + "-" + q["account_id"][0]
            return self.reply(200, {"roleCredentials": {"accessKeyId": key, "secretAccessKey": "secret-" + key, "sessionToken": "t", "expiration": 4102444800000}})
        self.reply(404, {})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        body = raw.decode()
        if self.headers.get("X-Amz-Target") == "AmazonSSM.GetParameters":
            key = self.signer(raw, "ssm")
            asked = json.loads(body)
            log.append(f"ssm:{len(asked['Names'])}")
            if len(asked["Names"]) > 10 or not asked["WithDecryption"]:
                problems.append("bad GetParameters input")
            if flaky.get("ssm", 0) > 0:
                flaky["ssm"] -= 1
                return self.reply(400, {"__type": "ThrottlingException", "message": "Rate exceeded"})
            if key == "DENIED":
                return self.reply(400, {"__type": "AccessDeniedException", "Message": "User is not authorized"})
            found, known = [], set()
            for n in asked["Names"]:
                if n == "/who":
                    found.append({"Name": n, "Value": key, "Version": 1})
                elif n.startswith("arn:"):
                    found.append({"Name": n.split(":parameter")[1], "ARN": n, "Value": "by-arn"})
                    known.add(n)
                elif n.split(":")[0] in PARAMS:
                    base, _, sel = n.partition(":")
                    p = {"Name": base, "Value": PARAMS[base], "Type": KEPT.get(base, {}).get("Type", "SecureString")}
                    if sel:
                        p["Selector"] = ":" + sel
                    found.append(p)
            got = known | {p["Name"] + p.get("Selector", "") for p in found}
            return self.reply(200, {"Parameters": found[::-1], "InvalidParameters": [n for n in asked["Names"] if n not in got]})
        if self.headers.get("X-Amz-Target") == "AmazonSSM.GetParametersByPath":
            key, asked = self.signer(raw, "ssm"), json.loads(body)
            path, token = asked.get("Path", ""), asked.pop("NextToken", None)
            log.append(f"path:{path}:{self.headers['Authorization'].split('/')[2]}")
            if asked != {"Path": path, "Recursive": False, "WithDecryption": True, "MaxResults": 10} or not re.fullmatch("(/[^/*]+)+", path):
                problems.append(f"bad GetParametersByPath input {asked}")
            if flaky.get("ssm", 0) > 0:
                flaky["ssm"] -= 1
                return self.reply(400, {"__type": "ThrottlingException", "message": "Rate exceeded"})
            if key == "DENIED":
                return self.reply(400, {"__type": "AccessDeniedException", "Message": "User is not authorized"})
            found = [n for n in PARAMS if n.startswith(path + "/") and "/" not in n[len(path) + 1:]]
            # Like the real one, which can give an empty page before the ones with the answer.
            if token is None:
                return self.reply(200, {"Parameters": [], "NextToken": '0"'})
            at = int(token.rstrip('"'))
            page = [{"Name": n, "Value": PARAMS[n], "Type": PLAIN_TYPES.get(n, "SecureString"), "Version": 1} for n in found[at:at + 10]]
            return self.reply(200, {"Parameters": page, **({"NextToken": f'{at + 10}"'} if at + 10 < len(found) else {})})
        if self.headers.get("X-Amz-Target") == "AmazonSSM.DescribeParameters":
            key, asked = self.signer(raw, "ssm"), json.loads(body)
            if key == "DENIED":
                return self.reply(400, {"__type": "AccessDeniedException", "Message": "User is not authorized"})
            name = asked["ParameterFilters"][0]["Values"][0]
            if asked["ParameterFilters"] != [{"Key": "Name", "Option": "Equals", "Values": [name]}]:
                problems.append(f"bad DescribeParameters input {asked}")
            # Like the real one, which can give an empty page before the one with the answer.
            if "NextToken" not in asked:
                return self.reply(200, {"Parameters": [], "NextToken": 'more"'})
            return self.reply(200, {"Parameters": [{"Name": name, **KEPT[name]}] if name in KEPT else []})
        if self.headers.get("X-Amz-Target") == "AmazonSSM.PutParameter":
            self.signer(raw, "ssm")
            puts.append(json.loads(body))
            if puts[-1]["Value"] == "refused":
                return self.reply(400, {"__type": "ValidationException", "message": "Value 'refused' failed"})
            return self.reply(200, {"Version": 8, "Tier": "Standard"})
        if self.headers.get("X-Amz-Target", "").startswith("secretsmanager."):
            return self.secrets(self.headers["X-Amz-Target"].split(".")[1], self.signer(raw, "secretsmanager"), json.loads(body))
        if self.path == "/token":
            q = json.loads(body)
            log.append("oidc")
            if q != {"clientId": "cid", "clientSecret": "csecret", "grantType": "refresh_token", "refreshToken": "refresh-1"}:
                return self.reply(400, {"error": "invalid_grant"})
            return self.reply(200, {"accessToken": "sso-fresh", "expiresIn": 28800, "refreshToken": "refresh-2", "tokenType": "Bearer"})
        if self.path == "/v1/token":
            log.append("signin")
            self.check_dpop()
            q = json.loads(body)
            if q != {"clientId": "lid", "grantType": "refresh_token", "refreshToken": "lr-1"}:
                problems.append(f"bad signin body {q}")
            return self.reply(200, {"accessToken": {"accessKeyId": "LOGIN2", "secretAccessKey": "secret-LOGIN2", "sessionToken": "t2"}, "tokenType": "aws_sigv4", "expiresIn": 900, "refreshToken": "lr-2"})
        q = {k: v[0] for k, v in parse_qs(body).items()}
        if q.get("Action") == "AssumeRole":
            by = self.signer(raw, "sts")
            key = f"{by}>{q['RoleArn'].rsplit('/', 1)[1]}" + (f"+{q['ExternalId']}" if "ExternalId" in q else "")
        elif q.get("Action") == "AssumeRoleWithWebIdentity":
            if "Authorization" in self.headers:
                problems.append("web identity call was signed")
            key = f"WEB-{q['WebIdentityToken']}>{q['RoleArn'].rsplit('/', 1)[1]}"
        else:
            return self.reply(404, {})
        key = key.replace("/", "_")
        esc = key.replace(">", "&gt;")
        act = q["Action"]
        self.reply(200, f"<{act}Response xmlns=\"https://sts.amazonaws.com/doc/2011-06-15/\"><{act}Result><AssumedRoleUser><AssumedRoleId>A:b</AssumedRoleId><Arn>arn:aws:sts::123456789012:assumed-role/x/y</Arn></AssumedRoleUser><Credentials><AccessKeyId>{esc}</AccessKeyId><SecretAccessKey>secret-{esc}</SecretAccessKey><SessionToken>tok+/=</SessionToken><Expiration>{now(3600)}</Expiration></Credentials></{act}Result></{act}Response>", "text/xml")

    def secrets(self, action, key, asked):
        name = asked.get("SecretId", asked.get("Name"))
        region = self.headers["Authorization"].split("/")[2]
        log.append(f"{action}:{name}:{region}")
        if key == "DENIED":
            return self.reply(400, {"__type": "AccessDeniedException", "Message": "User is not authorized"})
        if flaky.get("secrets", 0) > 0:
            flaky["secrets"] -= 1
            return self.reply(400, {"__type": "ThrottlingException", "message": "Rate exceeded"})
        if name == "app/dev/deleted":
            return self.reply(400, {"__type": "InvalidRequestException", "Message": "You can't perform this operation on the secret because it was marked for deletion."})
        if action in ("GetSecretValue", "DescribeSecret"):
            if name == "app/dev/binary":
                return self.reply(200, {"Name": name, "SecretBinary": "AAEC"})
            if name not in SECRETS:
                return self.reply(400, {"__type": "ResourceNotFoundException", "Message": "Secrets Manager can't find the specified secret."})
            return self.reply(200, {"Name": name, **({"SecretString": SECRETS[name]} if action == "GetSecretValue" else {})})
        token = asked.pop("ClientRequestToken", "")
        if not 32 <= len(token) <= 64:
            problems.append(f"bad ClientRequestToken {token!r}")
        if action != ("PutSecretValue" if name in SECRETS else "CreateSecret"):
            problems.append(f"{action} on {name}")
        puts.append(asked)
        if "refused" in asked["SecretString"]:
            return self.reply(400, {"__type": "InvalidParameterException", "Message": f"Bad value {asked['SecretString']}"})
        self.reply(200, {"Name": name, "VersionId": "version-id"})

    def check_dpop(self):
        try:
            h, c, s = self.headers["DPoP"].split(".")
            head, claims, sig = json.loads(b64d(h)), json.loads(b64d(c)), b64d(s)
            x, y = (int.from_bytes(b64d(head["jwk"][k]), "big") for k in "xy")
            pub = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
            assert pub.public_numbers() == KEY.public_key().public_numbers(), "wrong key"
            assert len(sig) == 64, "signature length"
            pub.verify(encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")), f"{h}.{c}".encode(), ec.ECDSA(hashes.SHA256()))
            assert (head["typ"], head["alg"], claims["htm"]) == ("dpop+jwt", "ES256", "POST")
            assert claims["htu"] == f"http://{self.headers['Host']}/v1/token", claims["htu"]
        except Exception as e:
            problems.append(f"bad DPoP proof: {e!r}")


def build_assets():
    """The files of release 99.0.0 for this platform, and the program inside."""
    buf = io.BytesIO()
    if WINDOWS:
        installer, archive = "install.ps1", "envfuse-windows-x64.zip"
        with open(BIN, "rb") as f, zipfile.ZipFile(buf, "w") as z:
            program = f.read() + b"99.0.0"
            z.writestr("envfuse.exe", program)
    else:
        system = {"Linux": "linux", "Darwin": "macos"}[platform.system()]
        cpu = {"x86_64": "x64", "aarch64": "arm64", "arm64": "arm64"}[platform.machine()]
        installer, archive = "install.sh", f"envfuse-{system}-{cpu}.tar.gz"
        program = b"#!/bin/sh\necho envfuse 99.0.0\n"
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            info = tarfile.TarInfo("envfuse")
            info.size, info.mode = len(program), 0o755
            t.addfile(info, io.BytesIO(program))
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", installer), "rb") as f:
        script = f.read()
    return program, {installer: script, archive: buf.getvalue(), "checksums.txt": f"{hashlib.sha256(buf.getvalue()).hexdigest()}  {archive}\n".encode()}


RELEASES = "/lukeshay/envfuse/releases"
NEW_PROGRAM, ASSETS = build_assets()
latest = ["99.0.0"]
server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{server.server_port}"

BOTO = """
import sys, botocore.session
s = botocore.session.Session(profile=sys.argv[1] or None)
try:
    c = s.get_credentials()
    print(c.get_frozen_credentials().access_key if c else 'ERROR')
except Exception as e:
    print('ERROR', file=sys.stdout); print(repr(e), file=sys.stderr)
"""


class Home:
    def __init__(self, config="", credentials="", files=None):
        self.dir = tempfile.mkdtemp()
        for name, text in {".aws/config": config, ".aws/credentials": credentials, **(files or {})}.items():
            path = os.path.join(self.dir, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text.replace("$HOME", self.dir).replace("$URL", URL))
        with open(os.path.join(self.dir, "envfuse.json"), "w") as f:
            json.dump({"env": {"WHO": "ssm:///who"}}, f)

    def env(self, extra):
        system = {k: os.environ[k] for k in ("SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP") if WINDOWS and k in os.environ}
        return {**system, "HOME": self.dir, "USERPROFILE": self.dir, "PATH": os.environ["PATH"], "AWS_REGION": "us-west-2", "AWS_DEFAULT_REGION": "us-west-2", "AWS_ENDPOINT_URL": URL,
                "AWS_EC2_METADATA_DISABLED": "true", **{k: v.replace("$HOME", self.dir).replace("$URL", URL) for k, v in extra.items()}}

    def read(self, name):
        with open(os.path.join(self.dir, name)) as f:
            return json.load(f)


def run(home, args, env=None, **kw):
    return subprocess.run([BIN, *args], cwd=home.dir, env=home.env(env or {}), capture_output=True, timeout=60, **{"text": True, **kw})


failed = 0


def check(name, ok, detail=""):
    global failed
    if problems:
        ok, detail = False, f"{detail} {problems}"
        problems.clear()
    failed += not ok
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n     {detail}"))


def same(name, want, make, env=None, profile=""):
    """botocore and envfuse must both end up with `want`."""
    a, b = make(), make()
    boto = subprocess.run([sys.executable, "-c", BOTO, profile], env=a.env(env or {}), capture_output=True, text=True, timeout=60)
    problems.clear()
    ours = run(b, [*(["--profile", profile] if profile else []), "--", "printenv", "WHO"], env)
    got = ours.stdout.strip() if ours.returncode == 0 else "ERROR"
    check(name, boto.stdout.strip() == want == got, f"want {want}, botocore {boto.stdout.strip()} {boto.stderr[-300:]}, ours {got} {ours.stderr}")
    return b, ours


def keys(k):
    return f"aws_access_key_id = {k}\naws_secret_access_key = secret-{k}\n"


sha1 = lambda s: hashlib.sha1(s.encode()).hexdigest()
START = "https://example.awsapps.com/start"
SSO_SESSION = f"[default]\nsso_session = corp\nsso_account_id = 123456789012\nsso_role_name = Admin Role\n[sso-session corp]\nsso_region = us-east-1\nsso_start_url = {START}\nsso_registration_scopes = sso:account:access\n"
SSO_LEGACY = f"[default]\nsso_region = us-east-1\nsso_start_url = {START}\nsso_account_id = 123456789012\nsso_role_name = Admin Role\n"
SSO_KEY = "SSO-Admin_Role-123456789012"


def sso_file(token, left, key="corp", **more):
    return {f".aws/sso/cache/{sha1(key)}.json": json.dumps({"startUrl": START, "region": "us-east-1", "accessToken": token, "expiresAt": now(left), **more})}


REFRESH = dict(clientId="cid", clientSecret="csecret", refreshToken="refresh-1", registrationExpiresAt=now(86400))
SESSION = "arn:aws:iam::123456789012:user/me"
LOGIN_FILE = f".aws/login/cache/{hashlib.sha256(SESSION.encode()).hexdigest()}.json"


def login_file(left, fmt=serialization.PrivateFormat.TraditionalOpenSSL):
    pem = KEY.private_bytes(serialization.Encoding.PEM, fmt, serialization.NoEncryption()).decode()
    return {LOGIN_FILE: json.dumps({"accessToken": {"accessKeyId": "LOGIN1", "secretAccessKey": "secret-LOGIN1", "sessionToken": "t1", "accountId": "123456789012", "expiresAt": now(left)},
                                    "tokenType": "aws_sigv4", "refreshToken": "lr-1", "clientId": "lid", "dpopKey": pem, "idToken": "keep-me"})}


LOGIN = f"login_session = {SESSION}\n"
PROC = 'credential_process = sh "$HOME/proc.sh" "a b"\n'
PROC_FILE = {"proc.sh": '#!/bin/sh\n[ "$1" = "a b" ] || exit 1\necho \'{"Version":1,"AccessKeyId":"PROC","SecretAccessKey":"secret-PROC"}\'\n'}
ENV = {"AWS_ACCESS_KEY_ID": "ENV", "AWS_SECRET_ACCESS_KEY": "secret-ENV", "AWS_SESSION_TOKEN": "env-token"}
CONTAINER = {"AWS_CONTAINER_CREDENTIALS_FULL_URI": "$URL/container", "AWS_CONTAINER_AUTHORIZATION_TOKEN": "container-secret"}
IMDS = {"AWS_EC2_METADATA_DISABLED": "false", "AWS_EC2_METADATA_SERVICE_ENDPOINT": "$URL"}
WEB = {"AWS_WEB_IDENTITY_TOKEN_FILE": "$HOME/jwt", "AWS_ROLE_ARN": "arn:aws:iam::1:role/ci", "AWS_ROLE_SESSION_NAME": "ci-run"}
ROLE = "role_arn = arn:aws:iam::1:role/"


def with_proc(*a, **k):
    k["files"] = {**k.get("files", {}), **PROC_FILE}
    h = Home(*a, **k)
    os.chmod(os.path.join(h.dir, "proc.sh"), 0o755)
    return h


def credentials():
    print("credential providers, against botocore")
    everything = lambda: with_proc("[default]\n" + keys("CONFIG") + PROC, "[default]\n" + keys("SHARED"))
    same("env", "ENV", everything, ENV)
    same("env beats AWS_PROFILE", "ENV", lambda: Home("[profile p]\n" + keys("P")), {**ENV, "AWS_PROFILE": "p"})
    same("--profile beats env", "P", lambda: Home("[profile p]\n" + keys("P")), ENV, "p")
    same("shared beats process and config", "SHARED", everything)
    same("process beats config", "PROC", lambda: with_proc("[default]\n" + keys("CONFIG") + PROC))
    same("config file", "CONFIG", lambda: Home("[default]\n" + keys("CONFIG")))
    same("AWS_PROFILE", "P", lambda: Home("[default]\n" + keys("D") + "[profile p]\n" + keys("P")), {"AWS_PROFILE": "p"})
    same("quoted profile with comments and nesting", "P", lambda: Home('# c\n[profile "my p"]\n; c\ns3 =\n  max = 1\n  aws_access_key_id = NO\nAWS_ACCESS_KEY_ID: P\naws_secret_access_key=secret-P\n'), {"AWS_PROFILE": "my p"})
    same("missing profile", "ERROR", lambda: Home("[default]\n" + keys("D")), {"AWS_PROFILE": "nope"})
    same("half a key pair", "ERROR", lambda: Home("[default]\naws_access_key_id = X\n"))
    role = "[default]\n" + ROLE + "a\nsource_profile = base\n"
    same("assume role", "BASE>a", lambda: Home(role, "[base]\n" + keys("BASE")))
    same("assume role with external id", "BASE>a+x1", lambda: Home(role + "external_id = x1\nduration_seconds = 900\n", "[base]\n" + keys("BASE")))
    same("assume role beats shared", "BASE>a", lambda: Home(role, "[default]\n" + keys("SHARED") + "[base]\n" + keys("BASE")))
    same("role chain", "BASE>b>a", lambda: Home("[default]\n" + ROLE + "a\nsource_profile = mid\n[profile mid]\n" + ROLE + "b\nsource_profile = base\n", "[base]\n" + keys("BASE")))
    same("role from its own keys", "SELF>a", lambda: Home("[default]\n" + ROLE + "a\nsource_profile = default\n" + keys("SELF")))
    same("role loop", "ERROR", lambda: Home("[default]\n" + ROLE + "a\nsource_profile = b\n[profile b]\n" + ROLE + "b\nsource_profile = default\n"))
    same("role with no source", "ERROR", lambda: Home("[default]\n" + ROLE + "a\n"))
    same("role from process", "PROC>a", lambda: with_proc("[default]\n" + ROLE + "a\nsource_profile = p\n[profile p]\n" + PROC))
    same("role from sso", SSO_KEY + ">a", lambda: Home("[profile r]\n" + ROLE + "a\nsource_profile = default\n" + SSO_SESSION, files=sso_file("sso-good", 7200)), {"AWS_PROFILE": "r"})
    same("role from Environment", "ENV>a", lambda: Home("[profile r]\n" + ROLE + "a\ncredential_source = Environment\n"), ENV, "r")
    same("role from EcsContainer", "CONTAINER>a", lambda: Home("[default]\n" + ROLE + "a\ncredential_source = EcsContainer\n"), CONTAINER)
    same("role from Ec2InstanceMetadata", "IMDS>a", lambda: Home("[default]\n" + ROLE + "a\ncredential_source = Ec2InstanceMetadata\n"), IMDS)
    same("web identity from env", "WEB-jwt.x>ci", lambda: Home("", "[default]\n" + keys("SHARED"), {"jwt": "jwt.x"}), WEB)
    same("web identity from profile", "WEB-jwt.x>w", lambda: Home("[default]\n" + ROLE + "w\nweb_identity_token_file = $HOME/jwt\n", files={"jwt": "jwt.x"}))
    same("web identity without role", "ERROR", lambda: Home(files={"jwt": "j"}), {"AWS_WEB_IDENTITY_TOKEN_FILE": "$HOME/jwt"})
    same("sso session beats shared", SSO_KEY, lambda: Home(SSO_SESSION, "[default]\n" + keys("SHARED"), sso_file("sso-good", 7200)))
    same("sso legacy", SSO_KEY, lambda: Home(SSO_LEGACY, files=sso_file("sso-good", 7200, START)))
    same("sso legacy expired", "ERROR", lambda: Home(SSO_LEGACY, files=sso_file("sso-good", -5, START)))
    same("sso not signed in", "ERROR", lambda: Home(SSO_SESSION))
    same("sso rejected token", "ERROR", lambda: Home(SSO_SESSION, files=sso_file("sso-bad", 7200)))
    log.clear()
    h, _ = same("sso refresh", SSO_KEY, lambda: Home(SSO_SESSION, files=sso_file("sso-old", -60, **REFRESH)))
    path = f".aws/sso/cache/{sha1('corp')}.json"
    saved = h.read(path)
    mode = stat.S_IMODE(os.stat(os.path.join(h.dir, path)).st_mode)
    check("sso refresh is saved privately", (saved["accessToken"], saved["refreshToken"], saved["clientId"], saved["startUrl"], WINDOWS or mode == 0o600) == ("sso-fresh", "refresh-2", "cid", START, True), f"{saved} {mode:o}")
    same("sso failed refresh uses the live token", SSO_KEY, lambda: Home(SSO_SESSION, files=sso_file("sso-good", 300, **{**REFRESH, "refreshToken": "bad"})))
    same("aws login", "LOGIN1", lambda: Home("[default]\n" + LOGIN, files=login_file(800)))
    same("shared beats aws login", "SHARED", lambda: Home("[default]\n" + LOGIN, "[default]\n" + keys("SHARED"), login_file(800)))
    same("aws login beats process", "LOGIN1", lambda: with_proc("[default]\n" + LOGIN + PROC, files=login_file(800)))
    h, _ = same("aws login refresh", "LOGIN2", lambda: Home("[default]\n" + LOGIN, files=login_file(-60)))
    saved = h.read(LOGIN_FILE)
    check("aws login refresh is saved", (saved["accessToken"]["accessKeyId"], saved["accessToken"]["accountId"], saved["refreshToken"], saved["idToken"]) == ("LOGIN2", "123456789012", "lr-2", "keep-me"), saved)
    pk8 = run(Home("[default]\n" + LOGIN, files=login_file(-60, serialization.PrivateFormat.PKCS8)), ["--", "printenv", "WHO"])
    check("aws login with a PKCS#8 key", pk8.stdout.strip() == "LOGIN2", pk8.stderr)
    same("process failure", "ERROR", lambda: Home("[default]\ncredential_process = false\n" + keys("CONFIG")))
    same("AWS_CREDENTIAL_FILE", "EC2FILE", lambda: Home(files={"ec2": "AWSAccessKeyId=EC2FILE\nAWSSecretKey=secret-EC2FILE\n"}), {"AWS_CREDENTIAL_FILE": "$HOME/ec2", **CONTAINER})
    same("boto config", "BOTO", lambda: Home(files={".boto": "[Credentials]\n" + keys("BOTO")}), CONTAINER)
    same("container beats instance", "CONTAINER", Home, {**CONTAINER, **IMDS})
    same("container token file", "CONTAINER", lambda: Home(files={"tok": "container-secret"}), {"AWS_CONTAINER_CREDENTIALS_FULL_URI": "$URL/container", "AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE": "$HOME/tok"})
    same("instance role", "IMDS", Home, IMDS)
    same("nothing configured", "ERROR", Home)
    r = run(Home(), ["--", "true"], {"AWS_CONTAINER_CREDENTIALS_FULL_URI": "http://evil.example/x"})
    check("container URL on another host is refused", r.returncode == 1 and "not an allowed host" in r.stderr, r.stderr)


CONFIG = {
    "vars": {
        "env": {"type": "string", "from": [{"env": "ENVIRONMENT"}, {"file": ".environment"}, {"env": "USER"}]},
        "ci": {"type": "boolean", "from": [{"env": "CI"}, {"value": False}]},
        "logLevel": {"type": "string", "from": [{"env": "LOG"}, {"value": "info"}]},
        "port": {"type": "number", "from": [{"value": 8080}]},
    },
    "defaults": {"ssm": {"region": "us-east-1"}},
    "env": {
        "P1": "ssm:///app/{env}/P1",
        "MAYBE": {"from": "ssm:///app/{env}/NOPE", "optional": "{!ci}"},
        "LOG_LEVEL": {"from": "ssm:///app/{env}/LOG", "default": "{logLevel}"},
        "PORT": {"default": "{port}"},
    },
}


def cli():
    print("cli")

    def go(conf, args, env=None, files=None, **kw):
        h = Home(files=files)
        with open(os.path.join(h.dir, "envfuse.json"), "w") as f:
            f.write(conf if isinstance(conf, str) else json.dumps(conf))
        return run(h, args, {**ENV, **(env or {})}, **kw)

    show = ["--", "sh", "-c", 'echo "$P1|${MAYBE-unset}|$LOG_LEVEL|$PORT"']
    r = go(CONFIG, ["--var", "env=dev", *show])
    check("--var, optional and default", r.stdout == "value-1|unset|info|8080\n", r)
    r = go(CONFIG, show, files={".environment": "dev\n"}, env={"USER": "me"})
    check("var from file beats later sources", r.stdout.startswith("value-1|"), r)
    r = go(CONFIG, show, files={".environment": "other\n"}, env={"ENVIRONMENT": "dev"})
    check("var from env beats file", r.stdout.startswith("value-1|"), r)
    r = go(CONFIG, ["--var", "env=dev", *show], env={"CI": "true"})
    check("missing required parameter fails in CI", r.returncode == 1 and r.stdout == "" and "MAYBE (ssm:///app/dev/NOPE)" in r.stderr, r)
    r = go(CONFIG, ["--var", "env=dev", *show], env={"P1": "mine", "LOG_LEVEL": "debug"})
    check("existing variables win", r.stdout == "mine|unset|debug|8080\n", r)
    log.clear()
    r = go({"env": {"A": {"from": "ssm:///app/dev/P1", "include": False}, "B": {"from": "{unset}", "include": "{1 > 2}"}, "C": {"default": "c", "include": "{'a' != 'b'}"}}},
           ["--", "sh", "-c", 'echo "${A-unset}|${B-unset}|$C"'])
    check("entries not included are neither fetched nor set", r.stdout == "unset|unset|c\n" and log == [], f"{r} {log}")
    r = go({"env": {"A": {"default": "a", "include": False}}}, ["--", "printenv", "A"], env={"A": "mine"})
    check("include leaves an existing variable alone", r.stdout == "mine\n", r)
    r = go({"vars": {"n": {"type": "number", "from": [{"value": 5}]}}, "env": {"A": {"default": "a", "include": "{n == '5'}"}}}, ["--", "true"])
    check("mixed types name the entry", r.returncode == 1 and "env.A: can't compare a number with a string" in r.stderr, r)
    r = go(CONFIG, show)
    check("unset var is named", r.returncode == 1 and 'unknown var "env"' in r.stderr, r)
    r = go(CONFIG, ["--var", "evn=dev", *show])
    check("undeclared --var fails", r.returncode == 1 and "--var evn" in r.stderr, r)
    r = go(CONFIG, ["--var", "env=dev", *show], env={"CI": "woodpecker"})
    check("any other value is true", r.returncode == 1 and "MAYBE" in r.stderr, r)
    r = go(CONFIG, ["--var", "env=dev", *show], env={"CI": "no"})
    check("no is false", r.returncode == 0 and "|unset|" in r.stdout, r)
    many = {"env": {f"P{i}": f"ssm:///app/dev/P{i}" for i in range(25)}}
    log.clear()
    r = go(many, ["--", "sh", "-c", "env | grep -c ^P[0-9]"])
    check("25 parameters in batches of 10", r.stdout == "25\n" and log == ["ssm:10", "ssm:10", "ssm:5"], f"{r} {log}")
    r = go({"env": {"T": "ssm:///app/dev/TRICKY", "V": "ssm:///app/dev/P1:3"}}, ["--", "sh", "-c", 'printf %s "$T"; printf "|%s" "$V"'])
    check("values survive intact, and version selectors work", r.stdout == PARAMS["/app/dev/TRICKY"] + "|value-1", r)
    flaky["ssm"] = 2
    r = go(many, ["--", "true"])
    check("throttling is retried", r.returncode == 0, r)
    r = go(many, ["--", "true"], env={"AWS_ACCESS_KEY_ID": "DENIED", "AWS_SECRET_ACCESS_KEY": "secret-DENIED"})
    check("AWS errors are shown without secrets", r.returncode == 1 and "AccessDeniedException: User is not authorized" in r.stderr and "secret-DENIED" not in r.stderr, r)
    log.clear()
    r = go({"env": {"A": {"default": "x{{y}}"}}}, ["--", "printenv", "A"])
    check("no AWS call without parameters", r.stdout == "x{y}\n" and log == [], r)
    r = go(CONFIG, ["--var", "env=dev", "--", "sh", "-c", "cat; exit 7"], input="hi")
    check("stdin and exit status pass through", (r.returncode, r.stdout) == (7, "hi"), r)
    r = go(CONFIG, ["--var=env=dev", "--", "sh", "-c", 'echo "$@"', "x", "--var", "a b"])
    check("command arguments are untouched", r.stdout == "--var a b\n", r)
    r = go(CONFIG, ["--var", "env=dev", "--", "no-such-command"])
    check("command not found is 127", r.returncode == 127, r)
    if sys.platform == "linux":
        r = go(CONFIG, ["--var", "env=dev", "--", "sh", "-c", "grep -E 'SigIgn|SigBlk' /proc/self/status; ls /proc/self/fd | wc -l"])
        check("child gets clean signals and descriptors", r.stdout.split() == ["SigBlk:", "0" * 16, "SigIgn:", "0" * 16, "4"], r)
    for name, bad, why in [
        ("unknown key", {"env": {}, "sources": {}}, 'unknown key "sources"'),
        ("typo in entry", {"env": {"A": {"from": "ssm:///a", "optonal": True}}}, 'unknown key "optonal"'),
        ("bad type", {"vars": {"a": {"type": "int"}}, "env": {}}, "vars.a.type"),
        ("unknown scheme", {"env": {"A": "vault:///a"}}, 'unknown source "vault"'),
        ("string var in optional", {"vars": {"s": {"from": [{"value": "x"}]}}, "env": {"A": {"from": "ssm:///a", "optional": "{s}"}}}, "must give a boolean"),
        ("duplicate variable", '{"env":{"A":"ssm:///a","A":"ssm:///b"}}', "duplicate key"),
        ("not JSON", "{", "not valid JSON"),
    ]:
        r = go(bad, ["--", "true"])
        check(f"config: {name}", r.returncode == 1 and why in r.stderr, r)
    paths(go)
    checking(go)
    checking_offline(go)
    exporting(go)
    overriding(go)
    exporting_to_github(go)
    starting()
    masking(go)
    secrets(go)
    schema(go)
    extending()
    h = Home(files={"sub/deep/x": ""})
    r = subprocess.run([BIN, "--", "printenv", "WHO"], cwd=os.path.join(h.dir, "sub/deep"), env=h.env(ENV), capture_output=True, text=True)
    check("config is found in a parent folder", r.stdout == "ENV\n", r)


def paths(go):
    dump = ["--", sys.executable, "-c", "import os, json; print(json.dumps(dict(os.environ)))"]

    def got(r, *names):
        env = json.loads(r.stdout or "{}")
        return {k: env[k] for k in names if k in env}

    names = [f"M{i}" for i in range(23)]
    conf = {"vars": {"env": {}}, "defaults": {"ssm": {"region": "eu-west-1"}}, "envFrom": ["ssm:///many/{env}/*"], "env": {}}
    log.clear()
    r = go(conf, ["--var", "env=dev", *dump], env={"AWS_REGION": ""})
    check("a path loads what's directly under it, across pages", got(r, *names, "TOO_HIGH", "TOO_LOW", "OTHER", "deep") == {f"M{i}": f"many-{i}" for i in range(23)}, r)
    check("each page is one call, in SSM's region", log == ["path:/many/dev:eu-west-1"] * 4, log)
    two = {"envFrom": ["ssm:///one/*", {"from": "ssm:///two/*"}], "env": {}}
    r = go(two, dump, env={"C": "mine", "A": ""})
    check("a later path wins over an earlier one, and the environment over both", got(r, "A", "B", "C") == {"A": "one-a", "B": "two-b", "C": "mine"}, r)
    r = go({**two, "env": {"A": {"default": "x", "include": False}, "B": "ssm:///app/dev/P1", "D": "ssm:///one/A"}}, dump)
    check("env wins over a path, and can leave a variable out", got(r, "A", "B", "C", "D") == {"B": "value-1", "C": "two-c", "D": "one-a"}, r)
    r = go({**two, "env": {"C": {"from": "ssm:///nope", "optional": True}}}, dump)
    check("env wins even if it finds nothing", "C" not in got(r, "C") and r.returncode == 0, r)
    log.clear()
    r = go({"envFrom": [{"from": "ssm:///one/*", "include": False}, {"from": "{unset}", "include": "{1 > 2}"}], "env": {}}, dump)
    check("paths not included aren't listed", r.returncode == 0 and log == [] and got(r, "A") == {}, (r, log))
    r = go({"envFrom": ["ssm:///none/*"], "env": {"X": "ssm:///nope"}}, dump)
    check("an empty path is an error, along with other missing values", r.returncode == 1 and r.stdout == "" and "envFrom[0] (ssm:///none/*)" in r.stderr and "X (ssm:///nope)" in r.stderr, r)
    r = go({"envFrom": [{"from": "ssm:///none/*", "optional": "{true}"}, "ssm:///two/*"], "env": {}}, dump)
    check("unless it's optional", r.returncode == 0 and got(r, "C") == {"C": "two-c"}, r)
    flaky["ssm"] = 2
    r = go(two, dump)
    check("throttled paths are retried", got(r, "C") == {"C": "two-c"}, r)
    denied = {"AWS_ACCESS_KEY_ID": "DENIED", "AWS_SECRET_ACCESS_KEY": "secret-DENIED"}
    r = go({"envFrom": [{"from": "ssm:///one/*", "optional": True}], "env": {}}, dump, env=denied)
    check("denied access to a path is an error, even if optional", r.returncode == 1 and "GetParametersByPath failed (credentials from env): AccessDeniedException" in r.stderr and "secret-DENIED" not in r.stderr, r)

    conf = {"envFrom": ["ssm:///one/*", "ssm:///two/*", {"from": "ssm:///none/*", "optional": True}], "env": {"P1": "ssm:///app/dev/P1", "A": {"default": "x", "include": False}}}
    r = go(conf, ["check"], env={"C": "mine"})
    lines = [l.split(maxsplit=1) for l in r.stdout.splitlines()]
    check("check lists what came from a path after env", r.returncode == 0 and lines[:2] == [["P1", "found         ssm:///app/dev/P1"], ["A", "not included"]] and sorted(lines[2:]) == [
        ["B", "found         ssm:///two/B"], ["C", "already set"], ["LIST", "found         ssm:///one/LIST"], ["PLAIN", "found         ssm:///one/PLAIN"], ["envFrom[2]", "skipped       ssm:///none/*"]], r)
    check("check shows no values from a path", not any(v in r.stdout + r.stderr for v in ("one-", "two-", "one,list", "mine")), r)
    r = go({"envFrom": ["ssm:///none/*"], "env": {}}, ["check"])
    check("check fails if a path is empty", r.returncode == 1 and r.stdout == "envFrom[0]  missing       ssm:///none/*\n" and "envFrom[0] (ssm:///none/*)" in r.stderr, r)
    r = go(conf, ["export", "--format", "json"], env={"C": "mine", "A": "mine"})
    check("export includes paths, and what's already set", r.returncode == 0 and list(json.loads(r.stdout or "{}").items())[0] == ("P1", "value-1")
          and json.loads(r.stdout) == {"P1": "value-1", "B": "two-b", "C": "mine", "LIST": "one,list", "PLAIN": "one-plain"}, r)
    r = go({"envFrom": ["ssm:///odd/*"], "env": {}}, ["export"])
    check("export names a parameter that isn't a plain name", r.returncode == 1 and "api-key can't be exported" in r.stderr and r.stdout == "", r)
    r = go(conf, dump, env={"C": "mine", "GITHUB_ACTIONS": "true"})
    check("only secrets that were used are masked", r.returncode == 0 and sorted(r.stderr.splitlines()) == ["::add-mask::two-b", "::add-mask::value-1"], r)
    r = go(conf, ["--override", *dump], env={"C": "mine", "A": "mine", "PLAIN": "mine"})
    check("--override covers what came from a path", got(r, "A", "C", "PLAIN") == {"A": "mine", "C": "two-c", "PLAIN": "one-plain"}, r)
    r = go(conf, ["--override", "export", "--format", "json"], env={"C": "mine"})
    check("and export --override does too", json.loads(r.stdout or "{}").get("C") == "two-c", r)
    r = go(conf, ["--override", "check"], env={"C": "mine"})
    check("and check --override", re.search(r"^C +found +ssm:///two/C$", r.stdout, re.M), r)
    log.clear()
    r = go(conf, ["check", "--offline"], env={"C": "mine"})
    check("check --offline lists the paths, without contacting AWS", r.returncode == 0 and log == [] and [l.split() for l in r.stdout.splitlines()][2:] == [
        [f"envFrom[{i}]", "not", "checked", f"ssm:///{p}/*"] for i, p in enumerate(("one", "two", "none"))], (r, log))
    r = go({"envFrom": ["ssm:///*"], "env": {}}, ["check", "--offline"])
    check("and checks them", r.returncode == 1 and "envFrom[0]: " in r.stderr, r)
    r = go(conf, ["set", "B", "v", "-y"])
    check("set only takes names in env", r.returncode == 1 and "B is not in env" in r.stderr, r)
    r = go({"env": {"A": "ssm:///one/*"}}, ["--", "true"])
    check("a * in env points to envFrom", r.returncode == 1 and "env.A: " in r.stderr and "envFrom" in r.stderr, r)
    r = go({"vars": {"env": {}}, "envFrom": ["ssm:///{env}/*"], "env": {}}, ["--var", "env=", "--", "true"])
    check("an empty var can't turn a path into the root", r.returncode == 1 and "envFrom[0]: " in r.stderr and problems == [], r)


def checking(go):
    conf = {"env": {"P1": "ssm:///app/dev/P1", "DB_PASS": "secretsmanager://app/dev/db#password", "LEVEL": {"from": "ssm:///nope", "default": "hidden"},
                    "MAYBE": {"from": "ssm:///nope", "optional": True}, "OFF": {"from": "ssm:///nope", "include": False}, "MINE": "ssm:///nope"}}
    r = go(conf, ["check"], env={"MINE": "hidden"})
    check("check shows where each variable comes from", r.returncode == 0 and [l.split(maxsplit=1) for l in r.stdout.splitlines()] == [
        ["P1", "found         ssm:///app/dev/P1"], ["DB_PASS", "found         secretsmanager://app/dev/db#password"], ["LEVEL", "default       ssm:///nope"],
        ["MAYBE", "skipped       ssm:///nope"], ["OFF", "not included"], ["MINE", "already set"]], r)
    check("check never shows a value", not any(v in r.stdout + r.stderr for v in ("hidden", "value-1", "p@ss")), r)
    r = go(conf, ["check"])
    check("check fails if a value is missing", r.returncode == 1 and "MINE     missing       ssm:///nope" in r.stdout and "MINE (ssm:///nope)" in r.stderr, r)
    r = go(CONFIG, ["--var", "env=dev", "check"])
    check("check uses vars", r.returncode == 0 and "ssm:///app/dev/" in r.stdout, r)
    for args in (["check", "--", "true"], ["check", "set", "A"]):
        r = go(conf, args)
        check(f"{' '.join(args)} is refused", r.returncode == 1 and "only one command at a time" in r.stderr, r)


def checking_offline(go):
    conf = {"vars": {"env": {"from": [{"env": "STAGE"}]}},
            "env": {"P1": "ssm:///app/{env}/P1", "DB_PASS": "secretsmanager://app/{env}/db#password", "LEVEL": {"from": "ssm:///nope", "default": "hidden"},
                    "MAYBE": {"from": "ssm:///nope", "optional": True}, "PLAIN": {"default": "hidden"}, "OFF": {"from": "ssm:///nope", "include": "{env == 'dev'}"}, "MINE": "vault:///nope"}}

    def bare(args, conf=conf, **more):
        """No credentials or region, and an AWS config that can't be read. Looking for credentials would reach the fake AWS."""
        h = Home("[broken", files={"envfuse.json": ""})
        with open(os.path.join(h.dir, "envfuse.json"), "w") as f:
            f.write(conf if isinstance(conf, str) else json.dumps(conf))
        env = {k: v for k, v in h.env({**IMDS, **more}).items() if k not in ("AWS_REGION", "AWS_DEFAULT_REGION")}
        return subprocess.run([BIN, *args], cwd=h.dir, env=env, capture_output=True, text=True, timeout=60)

    log.clear()
    r = bare(["--var", "env=prod", "check", "--offline"], MINE="hidden")
    check("check --offline needs no credentials or region", r.returncode == 0 and r.stderr == "" and r.stdout.splitlines() == [
        "P1       not checked   ssm:///app/prod/P1", "DB_PASS  not checked   secretsmanager://app/prod/db#password", "LEVEL    not checked   ssm:///nope",
        "MAYBE    not checked   ssm:///nope", "PLAIN    default", "OFF      not included", "MINE     already set"], r)
    check("check --offline never contacts AWS", log == [], log)
    r = bare(["--var", "env=prod", "check"], MINE="hidden")
    check("check without --offline does need them", r.returncode == 1, r)
    log.clear()
    r = go(conf, ["--var", "env=dev", "check", "--offline"], env={"MINE": "hidden"})
    check("nor when it has credentials", r.returncode == 0 and "OFF      not checked   ssm:///nope" in r.stdout and log == [], (r, log))
    r = bare(["--override", "--var", "env=prod", "check", "--offline"], {"env": {"A": "ssm:///a", "B": {"from": "ssm:///b", "include": False}}, "vars": {"env": {}}}, A="hidden", B="hidden")
    check("check --offline --override covers what's already set", r.returncode == 0 and r.stdout == "A  not checked   ssm:///a\nB  not included\n" and log == [], r)
    for name, bad, args, why in [
        ("not JSON", "{", [], "not valid JSON"),
        ("an unknown key", {"env": {"A": {"from": "ssm:///a", "optonal": True}}}, [], 'unknown key "optonal"'),
        ("an unset var", {"vars": {"env": {}}, "env": {"A": "ssm:///{env}"}}, [], 'env.A: unknown var "env"'),
        ("an undeclared --var", {"env": {}}, ["--var", "evn=dev"], "--var evn is not declared"),
        ("a bad expression", {"env": {"A": {"default": "a", "include": "{1 == '1'}"}}}, [], "env.A: can't compare a number with a string"),
        ("a bad address", {"env": {"A": "secretsmanager://a#"}}, [], "has no key after #"),
        ("an unknown source", {"env": {"A": "vault:///a"}}, [], 'unknown source "vault"'),
    ]:
        r = bare([*args, "check", "--offline"], bad)
        check(f"check --offline refuses {name}", r.returncode == 1 and r.stdout == "" and why in r.stderr and log == [], (r, log))
    for args in (["--offline", "--", "true"], ["export", "--offline"], ["set", "P1", "v", "--offline"]):
        r = go(conf, args)
        check(f"{' '.join(args)} is refused", r.returncode == 1 and r.stdout == "" and "--offline only works with check" in r.stderr and log == [], (r, log))


def exporting(go):
    conf = {"env": {"MINE": "ssm:///nope", "P1": "ssm:///app/dev/P1", "OFF": {"default": "x", "include": False}, "TRICKY": "ssm:///app/dev/TRICKY",
                    "DB_PASS": "secretsmanager://app/dev/db#password", "NONE": {"from": "ssm:///nope", "optional": True}, "QUOTE": {"default": "it's $HOME `id` \\"}}}
    want = {"MINE": "mine", "P1": "value-1", "TRICKY": PARAMS["/app/dev/TRICKY"], "DB_PASS": DB["password"], "QUOTE": "it's $HOME `id` \\"}
    mine = {"MINE": "mine", "OFF": "off"}
    utf8 = {"encoding": "utf-8"}
    r = go(conf, ["export", "--format", "json"], env=mine, **utf8)
    check("export prints what a command would see, in order", r.returncode == 0 and list(json.loads(r.stdout or "{}").items()) == list(want.items()), r)
    r = go(conf, ["export", "--format=shell"], env=mine, **utf8)
    dump = f"{r.stdout}\nexec '{sys.executable}' -c 'import os, json; print(json.dumps(dict(os.environ)))'"
    sh = subprocess.run(["sh", "-c", dump], capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": "/", **({"SYSTEMROOT": os.environ["SYSTEMROOT"]} if WINDOWS else {})})
    got = json.loads(sh.stdout or "{}")
    check("a shell reads the export back", {k: got.get(k) for k in want} == want and "OFF" not in got, (r, sh))
    r = go(conf, ["export"], env=mine, **utf8)
    check("a value the format can't hold is named, and nothing is printed", r.returncode == 1 and r.stdout == "" and "the value of QUOTE" in r.stderr and "`id`" not in r.stderr, r)
    del conf["env"]["QUOTE"]
    r = go(conf, ["export"], env=mine, **utf8)
    check("dotenv is the default", r.returncode == 0 and r.stdout == f"MINE='mine'\nP1='value-1'\nTRICKY='{want['TRICKY']}'\nDB_PASS='{want['DB_PASS']}'\n", r)
    r = go(conf, ["export", "--format", "docker"], env={**mine, "TRICKY": "a b"}, **utf8)
    check("docker values aren't quoted", r.stdout == f"MINE=mine\nP1=value-1\nTRICKY=a b\nDB_PASS={want['DB_PASS']}\n", r)
    r = go(conf, ["export"])
    check("export fails if a value is missing", r.returncode == 1 and r.stdout == "" and "MINE (ssm:///nope)" in r.stderr, r)


def overriding(go):
    s = {"from": "ssm:///nope"}
    conf = {"env": {"P1": "ssm:///app/dev/P1", "TOKEN": "secretsmanager://app/dev/token", "LEVEL": {**s, "default": "info"}, "PORT": {"default": 1},
                    "KEPT": {**s, "optional": True}, "NONE": {**s, "optional": True}, "OFF": {"from": "ssm:///app/dev/P1", "include": False}}}
    # Windows ignores the case of a name, so the value to replace may be under another spelling.
    mine = {"p1" if WINDOWS else "P1": "mine", **{k: "mine" for k in ("TOKEN", "LEVEL", "PORT", "KEPT", "OFF")}}
    want = {"P1": "value-1", "TOKEN": "plain-token", "LEVEL": "info", "PORT": "1", "KEPT": "mine"}
    dump = ["--", sys.executable, "-c", "import os, json; print(json.dumps({k: os.environ.get(k) for k in " + repr([*conf["env"]]) + "}))"]
    log.clear()
    r = go({"env": {k: v for k, v in conf["env"].items() if k != "NONE"}}, dump, env=mine)
    check("without --override, nothing already set is fetched", json.loads(r.stdout or "{}") == {**{k: "mine" for k in conf["env"]}, "NONE": None} and log == [], (r, log))
    r = go(conf, ["--override", *dump], env=mine)
    check("--override replaces what's already set", json.loads(r.stdout or "{}") == {**want, "NONE": None, "OFF": "mine"}, r)
    if not WINDOWS:
        r = go(conf, ["--override", "--", "sh", "-c", "env | grep -c ^P1="], env=mine)
        check("a replaced variable is only there once", r.stdout == "1\n", r)
    r = go(conf, ["export", "--override", "--format", "json"], env=mine)
    check("export --override prints the config's values", list(json.loads(r.stdout or "{}").items()) == list(want.items()), r)
    r = go(conf, ["--override", "check"], env=mine)
    check("check --override looks everything up", r.returncode == 0 and [l.split(maxsplit=1) for l in r.stdout.splitlines()] == [
        ["P1", "found         ssm:///app/dev/P1"], ["TOKEN", "found         secretsmanager://app/dev/token"], ["LEVEL", "default       ssm:///nope"], ["PORT", "default"],
        ["KEPT", "already set   ssm:///nope"], ["NONE", "skipped       ssm:///nope"], ["OFF", "not included"]], r)
    check("check --override never shows a value", not any(v in r.stdout + r.stderr for v in ("mine", "value-1", "plain-token")), r)
    r = go(conf, ["--override", "--", "true"], env={**mine, "GITHUB_ACTIONS": "true"})
    check("--override masks only what it fetched", r.returncode == 0 and r.stderr.splitlines() == ["::add-mask::value-1", "::add-mask::plain-token"], r)
    for args in (["--", "true"], ["check"], ["export"]):
        r = go({"env": {"A": s}}, ["--override", *args], env={"A": "hunter2"})
        check(f"--override {args[0]} fails if a required value is missing", r.returncode == 1 and "A (ssm:///nope)" in r.stderr and "hunter2" not in r.stdout + r.stderr, r)
    r = go({"vars": {"env": {"from": [{"env": "STAGE"}]}}, "env": {"STAGE": {"default": "new"}, "A": {"default": "{env}"}}}, ["--override", "export"], env={"STAGE": "old"})
    check("--override doesn't change vars", r.stdout == "STAGE='new'\nA='old'\n", r)
    for args in (["set", "P1", "x"], ["init"], ["schema"], ["update"], ["version"]):
        r = go(conf, ["--override", *args])
        check(f"--override {args[0]} is refused", r.returncode == 1 and r.stdout == "" and "--override only works with" in r.stderr, r)


def read_github_env(data):
    """Reads the file that $GITHUB_ENV names, as GitHub documents it: NAME=value, or NAME<<DELIMITER,
    lines, DELIMITER. Splits on \\n alone, so that a stray \\r shows up."""
    out, lines = {}, iter(data.decode().split("\n"))
    for line in lines:
        name, mark, end = line.partition("<<")
        if mark and "=" not in name:
            value = []
            while (part := next(lines)) != end:
                value.append(part)
            out[name] = "\n".join(value)
        elif line:
            name, _, out[name] = line.partition("=")
    return out


def exporting_to_github(go):
    tricky = {"PLAIN": "x", "EMPTY": "", "LINES": "a\nb", "ENDS": "a\n", "ENDS_TWICE": "a\n\n", "STARTS": "\n\na", "ONLY": "\n", "SPACES": " \ta ", "PERCENT": "100%0A%25 %",
              "QUOTES": "it's \"$HOME\" `id` \\", "UNICODE": "é 日本 \U0001f511 \u2028x", "INJECT": "x\nEVIL=1\nEVIL<<EOF\n1\nEOF", "GITHUB_TOKEN": "t"}
    github = ["export", "--format", "github"]
    conf = {"env": {"MINE": "ssm:///nope", "TRICKY": "ssm:///app/dev/TRICKY", "TLS_KEY": "secretsmanager://app/dev/tls-key", **{k: {"default": v} for k, v in tricky.items()}}}
    want = {"MINE": "mine", "TRICKY": PARAMS["/app/dev/TRICKY"], "TLS_KEY": SECRETS["app/dev/tls-key"], **tricky}
    # In bytes, as text mode would hide a \\r.
    r = go(conf, github, env={"MINE": "mine"}, text=False)
    got = read_github_env(b"OLD=1\n" + r.stdout) if r.returncode == 0 else {}
    check("GitHub reads the export back", list(got.items()) == [("OLD", "1"), *want.items()], r)
    check("the export for GitHub has no carriage returns", r.returncode == 0 and b"\r" not in r.stdout, r)
    again = go(conf, github, env={"MINE": "mine"}, text=False)
    ends = [set(re.findall(rb"<<(envfuse_[0-9a-f-]{36})\n", x.stdout)) for x in (r, again)]
    check("each variable has its own delimiter, new on each run", [len(e) for e in ends] == [len(want)] * 2 and not ends[0] & ends[1], ends)
    r = go({"env": {"TOKEN": "secretsmanager://app/dev/token"}}, github, env={"GITHUB_ACTIONS": "true"})
    check("the export for GitHub masks, but not in the file", r.stderr == "::add-mask::plain-token\n" and "::add-mask::" not in r.stdout and "plain-token" in r.stdout, r)
    for name, value, why in [("NODE_OPTIONS", "hunter2", "GitHub doesn't let a step set NODE_OPTIONS"), ("GITHUB_SHA", "hunter2", "GITHUB_SHA can't be exported"),
                             ("RUNNER_OS", "hunter2", "RUNNER_OS can't be exported"), ("A-B", "hunter2", "A-B can't be exported"), ("CRLF", "hunter2\r\nx", "the value of CRLF has a carriage return")]:
        r = go({"env": {"FIRST": {"default": "x"}, name: {"default": value}}}, github)
        check(f"the export for GitHub refuses {name}, and prints nothing", r.returncode == 1 and r.stdout == "" and why in r.stderr and "hunter2" not in r.stderr, r)


def starting():
    def fresh(files=None):
        h = Home(files=files)
        os.remove(os.path.join(h.dir, "envfuse.json"))
        return h

    spec = json.loads(subprocess.run([BIN, "schema"], capture_output=True, text=True).stdout)
    h = fresh()
    r = run(h, ["init"])
    check("init creates a valid config", r.returncode == 0 and Draft7Validator(spec).is_valid(h.read("envfuse.json")) and list(h.read("envfuse.json")["env"]) == ["DATABASE_URL", "LOG_LEVEL"], r)
    before = h.read("envfuse.json")
    r = run(h, ["init"])
    check("init never replaces a config", r.returncode == 1 and "already exists" in r.stderr and h.read("envfuse.json") == before, r)
    h = fresh({".env": "P1=hunter2\nexport P2='hunter2'\n"})
    r = run(h, ["init", ".env", "-c", "conf.json"])
    with open(os.path.join(h.dir, "conf.json")) as f:
        text = f.read()
    check("init takes the names from a .env file, but not the values", r.returncode == 0 and list(json.loads(text)["env"]) == ["P1", "P2"] and "hunter2" not in text + r.stdout and "`envfuse set --from .env`" in r.stdout, (r, text))
    with open(os.path.join(h.dir, "conf.json"), "w") as f:
        f.write(re.sub("ssm:///[^/]+/", "ssm:///app/", text))
    r = run(h, ["-c", "conf.json", "--", "printenv", "P2"], ENV)
    check("the new config works", r.stdout == "value-2\n", r)
    for name, args, why in [("a missing file", ["init", "nope"], "cannot read nope"), ("an empty file", ["init", "empty"], "empty has no variables")]:
        h = fresh({"empty": "# nothing\n"})
        r = run(h, args)
        check(f"init refuses {name}", r.returncode == 1 and why in r.stderr and not os.path.exists(os.path.join(h.dir, "envfuse.json")), r)


def masking(go):
    conf = {"env": {"P1": "ssm:///app/dev/P1", "PLAIN": "ssm:///app/dev/PLAIN", "TOKEN": "secretsmanager://app/dev/token", "KEY": "secretsmanager://app/dev/tls-key",
                    "LEVEL": {"default": "info"}, "NONE": {"from": "ssm:///nope", "optional": True}}}
    masks = ["::add-mask::value-1", "::add-mask::plain-token", "::add-mask::line1", "::add-mask::line2"]
    here = {"GITHUB_ACTIONS": "true"}
    r = go(conf, ["--", "printenv", "PLAIN"], env=here)
    check("only secrets are masked, and not on stdout", r.stdout == "plain-value\n" and r.stderr.splitlines() == masks, r)
    r = go(conf, ["export", "--format", "json"], env=here)
    check("export masks too", json.loads(r.stdout or "{}").get("P1") == "value-1" and r.stderr.splitlines() == masks, r)
    r = go(conf, ["check"], env=here)
    check("check still shows no values", r.returncode == 0 and "value-1" not in r.stdout + r.stderr, r)
    for name, env in [("outside GitHub Actions", {}), ("with ENVFUSE_NO_MASK", {**here, "ENVFUSE_NO_MASK": "1"})]:
        r = go(conf, ["--", "true"], env=env)
        check(f"nothing is masked {name}", r.returncode == 0 and r.stderr == "", r)


def secrets(go):
    s = "secretsmanager://"
    conf = {"defaults": {"secretsmanager": {"region": "eu-west-1"}, "ssm": {"region": "us-east-1"}}, "env": {
        "TOKEN": s + "app/dev/token", "DB_USER": s + "app/dev/db#username", "DB_PASS": s + "app/dev/db#password", "DB_PORT": s + "app/dev/db#port",
        "DB_TLS": s + "app/dev/db#tls", "PARTNER": f"{s}{SECRET_ARN}#token", "TLS_KEY": s + "app/dev/tls-key", "P1": "ssm:///app/dev/P1",
        "NONE": {"from": s + "app/dev/db#none", "default": "d1"}, "NO_KEY": {"from": s + "app/dev/db#nope", "default": "d2"},
        "NO_SECRET": {"from": s + "app/dev/nope", "optional": True}}}
    dump = [sys.executable, "-c", "import os, json; print(json.dumps(dict(os.environ)))"]
    log.clear()
    r = go(conf, ["--", *dump], env={"AWS_REGION": ""})
    got = json.loads(r.stdout or "{}")
    check("secrets, their keys and parameters load together", {k: got.get(k) for k in conf["env"]} == {
        "TOKEN": "plain-token", "DB_USER": "admin", "DB_PASS": DB["password"], "DB_PORT": "5432", "DB_TLS": "true", "PARTNER": "by-arn",
        "TLS_KEY": "line1\nline2\n", "P1": "value-1", "NONE": "d1", "NO_KEY": "d2", "NO_SECRET": None}, r)
    names = ["app/dev/token", "app/dev/db", SECRET_ARN, "app/dev/tls-key", "app/dev/nope"]
    check("each secret is fetched once, in its own region", log == ["ssm:1", *(f"GetSecretValue:{n}:eu-west-1" for n in names)], log)
    log.clear()
    r = go({"env": {"A": s + "app/dev/token"}}, ["--", "printenv", "A"])
    check("AWS_REGION covers secrets, and SSM isn't called", r.stdout == "plain-token\n" and log == ["GetSecretValue:app/dev/token:us-west-2"], (r, log))
    r = go({"env": {"A": s + "app/dev/token"}}, ["--", "true"], env={"AWS_REGION": "", "AWS_DEFAULT_REGION": ""})
    check("a missing region names the right setting", r.returncode == 1 and "defaults.secretsmanager.region" in r.stderr, r)
    flaky["secrets"] = 2
    r = go({"env": {"A": s + "app/dev/token"}}, ["--", "printenv", "A"])
    check("throttled secrets are retried", r.stdout == "plain-token\n", r)
    r = go({"env": {"A": s + "app/dev/nope", "B": s + "app/dev/db#nope", "C": "ssm:///nope"}}, ["--", "true"])
    check("missing secrets and keys are listed", r.returncode == 1 and all(x in r.stderr for x in ("A (secretsmanager://app/dev/nope)", "B (secretsmanager://app/dev/db#nope)", "C (ssm:///nope)")), r)
    for name, uri, why, env in [
        ("a key of plain text", "app/dev/token#x", "isn't a JSON object", {}), ("a binary secret", "app/dev/binary", "is binary", {}),
        ("a deleted secret", "app/dev/deleted", "marked for deletion", {}),
        ("denied access", "app/dev/token", "GetSecretValue failed for app/dev/token (credentials from env): AccessDeniedException", {"AWS_ACCESS_KEY_ID": "DENIED", "AWS_SECRET_ACCESS_KEY": "secret-DENIED"}),
    ]:
        r = go({"env": {"A": {"from": s + uri, "optional": True}}}, ["--", "true"], env=env)
        check(f"{name} is an error, even if optional", r.returncode == 1 and why in r.stderr and "plain-token" not in r.stderr, r)


def extending():
    root = {"vars": {"env": {"from": [{"file": ".environment"}, {"value": "nope"}]}, "n": {"type": "number", "from": [{"value": 1}]}},
            "defaults": {"ssm": {"region": "eu-west-1"}, "secretsmanager": {"region": "eu-west-1"}},
            "env": {"P1": "ssm:///app/{env}/P1", "P2": "ssm:///app/{env}/P2", "TOKEN": "secretsmanager://app/dev/token", "NEW": "ssm:///app/{env}/NEW"}}
    app = {"extends": "../../envfuse.json", "defaults": {"ssm": {"region": "us-east-1"}},
           "env": {"PORT": {"default": 3000}, "P2": {"default": "mine"}, "NEW": {"default": "", "include": False}}}

    def go(files, args, folder="apps/web", env=None, h=None):
        h = h or Home(files={k: v if isinstance(v, str) else json.dumps(v) for k, v in files.items()})
        if "envfuse.json" in files:
            with open(os.path.join(h.dir, "envfuse.json"), "w") as f:
                f.write(files["envfuse.json"] if isinstance(files["envfuse.json"], str) else json.dumps(files["envfuse.json"]))
        os.makedirs(os.path.join(h.dir, folder), exist_ok=True)
        return subprocess.run([BIN, *args], cwd=os.path.join(h.dir, folder), env=h.env({**ENV, "AWS_REGION": "", **(env or {})}), capture_output=True, text=True, timeout=60)

    # The child's folder has the same file, which must not be the one that's read.
    tree = {"envfuse.json": root, ".environment": "dev", "apps/web/.environment": "prod", "apps/web/envfuse.json": app}
    as_json = ["export", "--format", "json"]
    log.clear()
    r = go(tree, as_json)
    check("a config inherits from its parent, in order", r.returncode == 0 and list(json.loads(r.stdout or "{}").items()) == [("P1", "value-1"), ("P2", "mine"), ("TOKEN", "plain-token"), ("PORT", "3000")], r)
    check("each source's region is inherited separately", log == ["ssm:1", "GetSecretValue:app/dev/token:eu-west-1"], log)
    r = go(tree, ["--", sys.executable, "-c", "import os; print(os.environ['P1'], os.environ['PORT'], 'NEW' in os.environ)"])
    check("a command runs with what's inherited", r.stdout == "value-1 3000 False\n", r)
    r = go(tree, as_json, folder="apps/web/src/deep")
    check("a config found in a parent folder can extend", r.returncode == 0 and '"PORT"' in r.stdout, r)
    r = go(tree, ["-c", os.path.join("apps", "web", "envfuse.json"), *as_json], folder=".")
    check("extends is relative to its own config, not the current folder", r.returncode == 0 and '"PORT"' in r.stdout and '"value-1"' in r.stdout, r)
    r = go({**tree, "apps/web/envfuse.json": {"env": {"A": {"default": "a"}}}}, as_json)
    check("nothing is inherited without extends", json.loads(r.stdout or "{}") == {"A": "a"}, r)
    r = go(tree, ["check"])
    check("check shows what's inherited", r.returncode == 0 and "ssm:///app/dev/P1" in r.stdout and re.search("NEW +not included", r.stdout), r)
    r = go(tree, ["--var", "env=prod", "check"])
    check("--var sets an inherited var", "ssm:///app/prod/P1" in r.stdout, r)
    r = go({**tree, "apps/web/envfuse.json": {**app, "vars": {"env": {"from": [{"file": ".environment"}]}}}}, ["check"])
    check("a redeclared var changes inherited entries", "ssm:///app/prod/P1" in r.stdout, r)
    puts.clear()
    r = go({**tree, "apps/web/envfuse.json": {"extends": "../../envfuse.json"}}, ["set", "NEW", "v", "-y"])
    check("set stores an inherited variable", r.returncode == 0 and [p["Name"] for p in puts] == ["/app/dev/NEW"], (r, puts))
    h = Home(files={k: json.dumps(v) if isinstance(v, dict) else v for k, v in tree.items()})
    with open(os.path.join(h.dir, "apps/web/envfuse.json"), "w") as f:
        json.dump({**app, "extends": os.path.join(h.dir, "envfuse.json")}, f)
    r = go({"envfuse.json": root}, as_json, h=h)
    check("extends takes an absolute path", r.returncode == 0 and '"value-1"' in r.stdout, r)
    r = go({**tree, "apps/shared.json": {"extends": "../envfuse.json", "env": {"P1": {"default": "shared"}, "S": {"default": "s"}}}, "apps/web/envfuse.json": {**app, "extends": "../shared.json"}}, as_json)
    check("a parent can extend another", json.loads(r.stdout or "{}") == {"P1": "shared", "P2": "mine", "TOKEN": "plain-token", "S": "s", "PORT": "3000"}, r)

    r = go({"envfuse.json": {"envFrom": ["ssm:///one/*"], "env": {"LIST": {"default": "root"}}}, "apps/web/envfuse.json": {"extends": "../../envfuse.json", "envFrom": ["ssm:///two/*"], "env": {"PLAIN": {"default": "", "include": False}}}}, as_json)
    check("a config's paths are added after the inherited ones", json.loads(r.stdout or "{}") == {"LIST": "root", "A": "one-a", "B": "two-b", "C": "two-c"}, r)
    r = go({"envfuse.json": {"envFrom": ["ssm:///none/*"], "env": {}}, "apps/web/envfuse.json": {"extends": "../../envfuse.json", "envFrom": ["ssm:///none/*"]}}, ["check"])
    check("an inherited path names its config", r.returncode == 1 and re.search(r"\n  envFrom\[0\] \(in .*envfuse.json\) \(ssm:///none/\*\)\n  envFrom\[0\] \(ssm:///none/\*\)", r.stderr), r)

    inherits = "envfuse.json, which it extends"
    for name, files, whys in [
        ("a config that extends itself", {"apps/web/envfuse.json": {"extends": "../web/./envfuse.json"}}, ["extends goes in a circle"]),
        ("a longer circle", {"envfuse.json": {"extends": "apps/web/../web/envfuse.json"}}, ["extends goes in a circle", " -> "]),
        ("a missing parent", {"apps/web/envfuse.json": {"extends": "../nope.json"}}, ["envfuse.json: cannot read ", "nope.json, which it extends"]),
        ("a parent's missing parent", {"envfuse.json": {"extends": "nope.json"}}, [inherits + ": cannot read ", "nope.json, which it extends"]),
        ("a parent that isn't JSON", {"envfuse.json": "{"}, [inherits + ": not valid JSON"]),
        ("a parent with an unknown key", {"envfuse.json": {**root, "sources": {}}}, [inherits + ': config: unknown key "sources"']),
        ("a parent with no env", {"envfuse.json": {}}, [inherits + ": config needs an env object"]),
        ("an unknown var in a parent's entry", {"envfuse.json": {"env": {"A": {"default": "{nope}"}}}}, ["env.A (in ", 'envfuse.json): unknown var "nope"']),
        ("a parent's var with the wrong type", {"envfuse.json": {**root, "vars": {**root["vars"], "n": {"type": "number", "from": [{"value": "x"}]}}}}, ['var "n" must be a number (declared in ', "envfuse.json)"]),
    ]:
        r = go({**tree, **files}, ["check"])
        check(f"extends: {name}", r.returncode == 1 and r.stdout == "" and all(w in r.stderr for w in whys), r)
    r = go({**tree, "apps/web/envfuse.json": {**app, "env": {"OWN": {"default": "{nope}"}}}}, ["check"])
    check("extends: a config's own mistake isn't put on its parent", r.returncode == 1 and 'env.OWN: unknown var "nope"' in r.stderr and "extends" not in r.stderr, r)
    if not WINDOWS:
        h = Home(files={k: json.dumps(v) if isinstance(v, dict) else v for k, v in tree.items()})
        os.symlink(os.path.join(h.dir, "apps"), os.path.join(h.dir, "apps/web/loop"))
        with open(os.path.join(h.dir, "apps/web/envfuse.json"), "w") as f:
            json.dump({"extends": "loop/web/envfuse.json"}, f)
        r = go({}, ["check"], h=h)
        check("extends: a circle through a link", r.returncode == 1 and "extends goes in a circle" in r.stderr, r)


def schema(go):
    """The schema and the parser must agree. `None` as the reason means the config is fine."""
    out = subprocess.run([BIN, "schema"], capture_output=True, text=True)
    spec = json.loads(out.stdout)
    Draft7Validator.check_schema(spec)
    valid = Draft7Validator(spec).is_valid
    with open(os.path.join(os.path.dirname(__file__), "..", "examples/envfuse.json")) as f:
        example = json.load(f)
    entry = lambda e: {"env": {"A": e}}
    var = lambda v: {"vars": {"a": v}, "env": {}}
    path = lambda *items: {"envFrom": [*items], "env": {}}
    for name, conf, ok in [
        ("example", example, True), ("test config", CONFIG, True), ("empty env", {"env": {}}, True),
        ("$schema key", {"$schema": "x", "env": {}}, True), ("no env", {}, False), ("not an object", [], False),
        ("extends without env", {"extends": "base.json"}, True), ("extends with env", {"extends": "./base.json", "env": {}}, True), ("extends with env list", {"extends": "base.json", "env": []}, False),
        ("extends empty", {"extends": "", "env": {}}, False), ("extends list", {"extends": ["base.json"], "env": {}}, False), ("extends null", {"extends": None, "env": {}}, False),
        ("unknown key", {"env": {}, "sources": {}}, False), ("env list", {"env": []}, False),
        ("entry with default only", entry({"default": 1.5}), True), ("empty entry", entry({}), False),
        ("optional alone", entry({"optional": True}), False), ("entry typo", entry({"default": "", "optonal": True}), False),
        ("entry number", entry(5), False), ("entry null", entry(None), False), ("default list", entry({"default": []}), False),
        ("optional number", entry({"default": "", "optional": 1}), False), ("optional text", entry({"default": "", "optional": "yes"}), False),
        ("include false", entry({"from": "ssm:///nope", "include": False}), True), ("include condition", entry({"default": "", "include": "{1 < 2 && 'a' == 'a'}"}), True),
        ("include number", entry({"default": "", "include": 1}), False), ("include text", entry({"default": "", "include": "true"}), False), ("include alone", entry({"include": True}), False),
        ("dashed var name", {"vars": {"log-level": {}}, "env": {}}, True), ("spaced var name", {"vars": {"a b": {}}, "env": {}}, False), ("var named true", {"vars": {"true": {}}, "env": {}}, False),
        ("path", path("ssm:///one/*"), True), ("path in a var", {**path("{'ssm:///one/*'}"), "vars": {}}, True), ("no paths", path(), True), ("path without env", {"envFrom": []}, False),
        ("path entry", path({"from": "ssm:///none/*", "optional": True}, {"from": "ssm:///none/*", "include": "{1 > 2}"}), True), ("path not in a list", {"envFrom": "ssm:///one/*", "env": {}}, False),
        ("path of nothing", path({"optional": True}), False), ("path with default", path({"from": "ssm:///one/*", "default": "x"}), False), ("path number", path(5), False), ("path include text", path({"from": "ssm:///one/*", "include": "no"}), False),
        ("root path", path("ssm:///*"), False), ("path with an empty part", path("ssm:///one//*"), False), ("path without *", path("ssm:///one/A"), False), ("path ending in part of a name", path("ssm:///one/A*"), False),
        ("path with two *", path("ssm:///*/one/*"), False), ("path without a leading slash", path("ssm://one/*"), False), ("path of secrets", path("secretsmanager:///one/*"), False), ("* in env", entry("ssm:///one/*"), False),
        ("unknown source", entry("vault:///a"), False), ("no source", entry("/a/b"), False), ("empty name", entry("ssm://"), False),
        ("secret", entry({"from": "secretsmanager://a#b", "include": False}), True), ("empty secret name", entry("secretsmanager://"), False), ("secret key alone", entry("secretsmanager://#b"), False), ("empty secret key", entry("secretsmanager://a#"), False),
        ("secrets region", {"defaults": {"secretsmanager": {"region": "us-east-1"}}, "env": {}}, True), ("secrets region typo", {"defaults": {"secretsmanager": {"regoin": "x"}}, "env": {}}, False),
        ("name with =", {"env": {"A=B": {"default": "x"}}}, False), ("empty variable name", {"env": {"": {"default": "x"}}}, False),
        ("var with nothing", var({}), True), ("var bad type", var({"type": "int"}), False), ("var from object", var({"from": {}}), False),
        ("var source empty", var({"from": [{}]}), False), ("var source double", var({"from": [{"env": "A", "file": "b"}]}), False),
        ("var source null", var({"from": [{"value": None}]}), False), ("var source env number", var({"from": [{"env": 1}]}), False),
        ("defaults unknown", {"defaults": {"s3": {}}, "env": {}}, False), ("region number", {"defaults": {"ssm": {"region": 1}}, "env": {}}, False),
    ]:
        r = go(conf, ["--var", "env=dev", "--", "true"] if "{env}" in json.dumps(conf) else ["--", "true"], files={"base.json": '{"env":{}}'})
        if conf is example:
            x = go(conf, ["--", "env"])
            got = dict(l.split("=", 1) for l in x.stdout.splitlines() if l.split("=")[0] in example["env"])
            check("example sets what it should", got == {
                "DATABASE_URL": "db", "SHARED_API_KEY": "shared", "PINNED_KEY": "sign", "PARTNER_TOKEN": "by-arn",
                "STRIPE_KEY": "plain-token", "DB_USER": "admin", "DB_PASSWORD": DB["password"],
                "LOG_LEVEL": "info", "CACHE_PREFIX": "app-dev", "MAX_CONNECTIONS": "10", "APP_ENV": "dev", "PORT": "3000",
                "TELEMETRY": "false", "PRIVILEGED_PORT": "false", "LOG_FORMAT": '{"env":"dev"}'}, x)
            x = go(conf, ["--", "printenv", "REGION_NAME"])
            check("example loads its path", x.stdout == "home\n", x)
            x = go(conf, ["--var", "debug=yes", "--", "sh", "-c", 'echo "$DEBUG_TOKEN|${PAGER_KEY-unset}"'])
            check("example with debug on", x.stdout == "dbg|unset\n", x)
            x = go(conf, ["--var", "env=prod", "--", "true"])
            check("included entries are required", x.returncode == 1 and "PAGER_KEY" in x.stderr and "DEPLOY_KEY" not in x.stderr and "LEGACY_TOKEN" not in x.stderr, x)
        check(f"schema agrees: {name}", valid(conf) == ok == (r.returncode == 0), f"want {ok}, schema {valid(conf)}, cli {r}")


def setting():
    print("set")
    conf = {"vars": {"env": {"from": [{"env": "ENVIRONMENT"}, {"value": "dev"}]}}, "defaults": {"ssm": {"region": "us-east-1"}},
            "env": {"NEW": {"from": "ssm:///app/{env}/NEW", "include": False}, "CUSTOM": "ssm:///app/{env}/CUSTOM", "PLAIN": "ssm:///app/{env}/PLAIN",
                    "PINNED": "ssm:///app/PINNED:3", "ARN": "ssm://arn:aws:ssm:us-east-1:123456789012:parameter/x", "FIXED": {"default": "x"},
                    "SECRET": "secretsmanager://app/{env}/token", "NEW_TOO": "ssm:///app/{env}/NEW", "NEW_SECRET": "secretsmanager://app/{env}/new", "DB_PASS": "secretsmanager://app/{env}/db#password",
                    "DB_NAME": "secretsmanager://app/{env}/db#name", "NEW_KEY": "secretsmanager://app/{env}/new#k", "PLAIN_KEY": "secretsmanager://app/{env}/token#k", "SECRET_ARN": "secretsmanager://" + SECRET_ARN}}

    def home(dotenv=""):
        return Home(files={"conf.json": json.dumps(conf), ".env": dotenv})

    def put(args, env=None, dotenv="", **kw):
        puts.clear()
        return run(home(dotenv), ["-c", "conf.json", *args], {**ENV, **(env or {})}, **{"input": "", **kw})

    new = {"Name": "/app/dev/NEW", "Value": "v", "Overwrite": True, "Type": "SecureString"}
    r = put(["set", "NEW", "v", "--yes"])
    check("set creates a SecureString", r.returncode == 0 and r.stdout == "Set NEW (version 8)\n" and puts == [new], (r, puts))
    r = put(["--var", "env=prod", "set", "-y", "NEW", "v"], {"NEW": "mine"})
    check("set uses vars, even if the variable is already set", puts == [{**new, "Name": "/app/prod/NEW"}], (r, puts))
    r = put(["set", "CUSTOM", "v", "-y"])
    check("set keeps the key, type and tier", puts == [{"Name": "/app/dev/CUSTOM", "Value": "v", "Overwrite": True, "Type": "SecureString", "KeyId": "alias/mine", "DataType": "text", "Tier": "Advanced"}], (r, puts))
    r = put(["set", "PLAIN", "v", "-y"])
    check("a String stays one", puts == [{"Name": "/app/dev/PLAIN", "Value": "v", "Overwrite": True, "Type": "String", "DataType": "text"}], (r, puts))
    tricky = PARAMS["/app/dev/TRICKY"] + "\n"
    r = put(["set", "NEW", "-y"], input=tricky + "\n", encoding="utf-8")
    check("set reads stdin", len(puts) == 1 and puts[0]["Value"] == tricky.replace("\n", "\r\n" if WINDOWS else "\n"), (r, puts))
    r = put(["set", "NEW", "-y", "--", "-v"])
    check("a value can start with a dash", len(puts) == 1 and puts[0]["Value"] == "-v", (r, puts))
    for name, args, why, kw in [
        ("unknown name", ["NOPE", "v"], "NOPE is not in env", {}),
        ("no from", ["FIXED", "v"], "env.FIXED has no from", {}),
        ("a pinned version", ["PINNED", "v"], "pinned to a version", {}),
        ("an ARN", ["ARN", "v"], "uses an ARN", {}),
        ("nothing on stdin", ["NEW"], "the value is empty", {}),
        ("too long", ["NEW"], "over SSM's 8 KB limit", {"input": "x" * 9000}),
        ("a denied lookup", ["NEW", "v"], "DescribeParameters failed", {"env": {"AWS_ACCESS_KEY_ID": "DENIED", "AWS_SECRET_ACCESS_KEY": "secret-DENIED"}}),
    ]:
        r = put(["set", "-y", *args], **kw)
        check(f"set refuses {name}", r.returncode == 1 and why in r.stderr and puts == [], (r, puts))
    r = put(["set", "NEW", "refused", "-y"])
    check("an error never shows the value", r.returncode == 1 and "PutParameter refused the value" in r.stderr and "'refused'" not in r.stderr, r)
    r = put(["set", "NEW", "v"], start_new_session=True)
    check("no terminal to confirm at needs --yes", r.returncode == 1 and "add --yes" in r.stderr and puts == [], (r, puts))
    r = put(["set", "SECRET", "v", "-y"])
    check("set updates a secret", r.stdout == "Set SECRET (version version-id)\n" and puts == [{"SecretId": "app/dev/token", "SecretString": "v"}], (r, puts))
    r = put(["set", "NEW_SECRET", "v", "-y"])
    check("set creates a secret", r.returncode == 0 and puts == [{"Name": "app/dev/new", "SecretString": "v"}], (r, puts))
    for name, want in [("DB_PASS", {**DB, "password": 'n"w'}), ("DB_NAME", {**DB, "name": 'n"w'})]:
        r = put(["set", name, 'n"w', "-y"])
        check(f"set {name} keeps the secret's other keys", len(puts) == 1 and puts[0]["SecretId"] == "app/dev/db" and json.loads(puts[0]["SecretString"]) == want, (r, puts))
    r = put(["set", "NEW_KEY", "v", "-y"])
    check("set creates a secret with one key", puts == [{"Name": "app/dev/new", "SecretString": '{"k":"v"}'}], (r, puts))
    r = put(["set", "SECRET", "-y"], input="x" * 9000)
    check("a secret can be longer than a parameter", len(puts) == 1 and len(puts[0]["SecretString"]) == 9000, r)
    for name, args, why, kw in [
        ("a key of plain text", ["PLAIN_KEY", "v"], "isn't a JSON object", {}), ("a secret's ARN", ["SECRET_ARN", "v"], "uses an ARN", {}),
        ("a secret that's too long", ["SECRET"], "over Secrets Manager's 64 KB limit", {"input": "x" * 66000}),
        ("a whole secret that's too long", ["DB_PASS"], "over Secrets Manager's 64 KB limit", {"input": "x" * 65500}),
    ]:
        r = put(["set", "-y", *args], **kw)
        check(f"set refuses {name}", r.returncode == 1 and why in r.stderr and puts == [], (r, puts))
    for name in ("SECRET", "DB_PASS"):
        r = put(["set", name, 'refused"', "-y"])
        check(f"an error never shows the value of {name}", r.returncode == 1 and "PutSecretValue refused the value" in r.stderr and 'refused\\"' not in r.stderr and DB["username"] not in r.stderr, r)

    def fill(dotenv, args=("-y",), **kw):
        return put(["set", "--from", ".env", *args], dotenv=dotenv, **kw)

    r = fill("# mine\nNEW='hush1'\nCUSTOM=\"hush2\nend\" # note\nDB_PASS=hush3\nSECRET=hush4\nDB_NAME=hush5\nFIXED=hush6\nOTHER=hush7\nARN=hush8\nPINNED=hush9\nPLAIN=\nhush10\n")
    done = "Set NEW (version 8)\nSet CUSTOM (version 8)\nSet DB_PASS (version version-id)\nSet DB_NAME (version version-id)\nSet SECRET (version version-id)\n"
    check("set --from stores each value", r.returncode == 0 and r.stdout == done and len(puts) == 4 and puts[0] == {**new, "Value": "hush1"}
          and (puts[1]["Name"], puts[1]["Value"], puts[1]["KeyId"]) == ("/app/dev/CUSTOM", "hush2\nend", "alias/mine") and puts[3] == {"SecretId": "app/dev/token", "SecretString": "hush4"}, (r, puts))
    check("and writes the keys of a secret together", len(puts) == 4 and puts[2]["SecretId"] == "app/dev/db" and json.loads(puts[2]["SecretString"]) == {**DB, "password": "hush3", "name": "hush5"}, puts)
    check("and says what it skips, without any value", "hush" not in r.stderr and all(why in r.stderr for why in (
        "env.FIXED has no from", "OTHER is not in env", "env.ARN uses an ARN", "env.PINNED is pinned", "PLAIN has no value", "line 13 isn't NAME=value")), r)
    r = fill("NEW_KEY=v\nNEW=$A ${B}\n")
    check("set --from creates a secret, and leaves $NAME as it is", puts == [{"Name": "app/dev/new", "SecretString": '{"k":"v"}'}, {**new, "Value": "$A ${B}"}], (r, puts))
    denied = {"env": {"AWS_ACCESS_KEY_ID": "DENIED", "AWS_SECRET_ACCESS_KEY": "secret-DENIED"}}
    for name, dotenv, why, kw in [
        ("nothing to set", "FIXED=hush\n", ".env has nothing to set", {}), ("an empty file", "", ".env has nothing to set", {}),
        ("a quote that's never closed", 'NEW=hush\nCUSTOM="hush\n', "the value of CUSTOM is never closed", {}),
        ("a value that's too long", "NEW=hush\nCUSTOM=" + "hush" * 2100, "CUSTOM: the value is over SSM's 8 KB limit", {}),
        ("keys that are too long together", "NEW=hush\nDB_PASS=" + "hush" * 9000 + "\nDB_NAME=" + "hush" * 9000, "app/dev/db would be over Secrets Manager's 64 KB limit", {}),
        ("a key of plain text", "NEW=hush\nPLAIN_KEY=hush", "app/dev/token isn't a JSON object", {}),
        ("a secret and its key", "NEW_SECRET=hush\nNEW_KEY=hush", "NEW_SECRET and NEW_KEY can't be set together", {}),
        ("different values for one place", "NEW=hush1\nNEW_TOO=hush2", "NEW and NEW_TOO have different values", {}),
        ("a denied lookup", "NEW=hush", "DescribeParameters failed", denied),
    ]:
        r = fill(dotenv, **kw)
        check(f"set --from refuses {name}", r.returncode == 1 and why in r.stderr and puts == [] and "hush" not in r.stdout + r.stderr, (r, puts))
    r = fill("NEW=hush\nNEW_TOO=hush\n")
    check("set --from stores a shared value once", r.returncode == 0 and puts == [{**new, "Value": "hush"}] and "Set NEW_TOO (" in r.stdout, (r, puts))
    r = fill("NEW=v\nDB_PASS=v2\nDB_NAME=refused\nPLAIN=v3\n")
    check("set --from says what was stored before a failure", r.returncode == 1 and r.stdout == "Set NEW (version 8)\n" and len(puts) == 2 and "PutSecretValue refused the value\n  already set: NEW\n  not set: DB_PASS, DB_NAME, PLAIN\n" in r.stderr, (r, puts))
    r = put(["set", "--from", "nope", "-y"])
    check("set --from refuses a missing file", r.returncode == 1 and "cannot read nope" in r.stderr, r)
    r = fill("NEW=hush", (), start_new_session=True)
    check("set --from needs --yes without a terminal", r.returncode == 1 and "add --yes" in r.stderr and puts == [], (r, puts))
    if WINDOWS:
        return

    def ask(args, typed, stdin=None, dotenv=""):
        """Runs in its own terminal, typing each answer once its prompt shows."""
        import pty

        puts.clear()
        h = home(dotenv)
        pid, fd = pty.fork()
        if pid == 0:
            if stdin is not None:
                r, w = os.pipe()
                os.write(w, stdin)
                os.close(w)
                os.dup2(r, 0)
            os.chdir(h.dir)
            os.execve(BIN, [BIN, "-c", "conf.json", *args], h.env(ENV))
        seen = b""
        for prompt, answer in [*typed, (None, b"")]:
            while prompt is None or prompt not in seen:
                try:
                    got = os.read(fd, 65536)
                except OSError:
                    got = b""
                if not got:
                    break
                seen += got
            if prompt is not None:
                os.write(fd, answer)
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        os.close(fd)
        return code, seen.decode().replace("\r\n", "\n")

    code, seen = ask(["set", "CUSTOM", "v"], [(b"[y/N] ", b"y\n")])
    check("set shows where it goes", code == 0 and "Set CUSTOM?\n  ssm:///app/dev/CUSTOM\n  us-west-2, replaces version 7\n[y/N] " in seen and len(puts) == 1, (code, seen, puts))
    code, seen = ask(["set", "NEW", "v"], [(b"us-west-2, new\r\n[y/N] ", b"\n")])
    check("only yes sets it", code == 1 and "Nothing was set." in seen and puts == [], (code, seen, puts))
    code, seen = ask(["set", "DB_PASS", "v"], [(b"secretsmanager://app/dev/db#password\r\n  us-west-2, replaces the current value\r\n[y/N] ", b"y\n")])
    check("set shows which key it replaces", code == 0 and len(puts) == 1, (code, seen, puts))
    code, seen = ask(["set", "DB_NAME", "v"], [(b"us-west-2, adds a key to the secret\r\n[y/N] ", b"n\n")])
    check("and says when it adds one", code == 1 and puts == [], (code, seen, puts))
    asked = """Skipping:
  FIXED_TOO is not in env
Set 4 variables?
  DB_PASS
    secretsmanager://app/dev/db#password
    us-west-2, replaces the current value
  DB_NAME
    secretsmanager://app/dev/db#name
    us-west-2, adds a key to the secret
  CUSTOM
    ssm:///app/dev/CUSTOM
    us-west-2, replaces version 7
  NEW
    ssm:///app/dev/NEW
    us-west-2, new
[y/N] """
    values = "DB_PASS=hush\nCUSTOM=hush\nFIXED_TOO=hush\nDB_NAME=hush\nNEW=hush\n"
    code, seen = ask(["set", "--from", ".env"], [(b"[y/N] ", b"y\n")], dotenv=values)
    check("set --from asks once, and shows where each goes", code == 0 and asked in seen and "hush" not in seen and len(puts) == 3, (code, seen, puts))
    code, seen = ask(["set", "--from", ".env"], [(b"[y/N] ", b"n\n")], dotenv=values)
    check("and sets nothing without a yes", code == 1 and "Nothing was set." in seen and puts == [], (code, seen, puts))
    code, seen = ask(["set", "NEW"], [(b"Value for NEW: ", b"hush\r"), (b"[y/N] ", b"yes\n")])
    check("set asks for the value without showing it", code == 0 and "hush" not in seen and puts == [{**new, "Value": "hush"}], (code, seen, puts))
    code, seen = ask(["set", "NEW"], [(b"[y/N] ", b"y\n")], stdin=b"piped\n")
    check("a piped value is still confirmed at the terminal", code == 0 and puts == [{**new, "Value": "piped"}], (code, seen, puts))


def on_terminal(h, args, env):
    """Runs with stderr on a terminal. Gives (exit code, stdout, stderr)."""
    import pty

    ours, theirs = pty.openpty()
    p = subprocess.Popen([BIN, *args], cwd=h.dir, env=h.env({"ENVFUSE_HOST": URL, **env}), stdout=subprocess.PIPE, stderr=theirs, text=True)
    out, _ = p.communicate(timeout=60)
    # Read before closing: macOS blocks on closing a terminal that has unread output.
    os.write(theirs, b"\0")
    err = b""
    while not err.endswith(b"\0"):
        err += os.read(ours, 65536)
    os.close(theirs)
    os.close(ours)
    return p.returncode, out, err[:-1].decode()


def notices(version):
    notice = f"envfuse 99.0.0 is available (you have {version})."
    h = Home()
    log.clear()
    code, out, err = on_terminal(h, ["version"], {})
    check("a new release is mentioned on stderr", (code, out) == (0, f"envfuse {version}\n") and notice in err, (code, out, err))
    code, out, err = on_terminal(h, ["--", "echo", "hi"], ENV)
    check("and before running a program", (code, out) == (0, "hi\n") and notice in err, (code, out, err))
    check("but looked up once a day", log.count("release:/latest") == 1, log)
    cache = os.path.join(h.dir, ".cache/envfuse/latest-version")
    with open(cache, "w") as f:
        f.write(f"{int(time.time()) - 90000} 99.0.0\n")
    latest[0] = version
    code, out, err = on_terminal(h, ["version"], {})
    check("a day later it looks again", log.count("release:/latest") == 2 and err == "", (log, err))
    latest[0] = ""
    code, out, err = on_terminal(Home(), ["version"], {})
    check("no releases is not an error", (code, err) == (0, ""), (code, out, err))
    latest[0] = "99.0.0"
    h = Home()
    for _ in range(2):
        code, out, err = on_terminal(h, ["version"], {"ENVFUSE_HOST": "http://127.0.0.1:1"})
        check("offline is silent", (code, err) == (0, ""), (code, out, err))
    log.clear()
    for name, env in [("CI", {"CI": "true"}), ("ENVFUSE_NO_UPDATE_CHECK", {"ENVFUSE_NO_UPDATE_CHECK": "1"})]:
        code, out, err = on_terminal(Home(), ["version"], env)
        check(f"{name} turns the check off", err == "" and log == [], (err, log))
    code, out, err = on_terminal(Home(), ["check", "--offline"], {})
    check("so does check --offline", (code, err) == (0, "") and log == [], (code, out, err, log))


def updates():
    print("updates")
    version = subprocess.run([BIN, "version"], capture_output=True, text=True).stdout.split()[1]
    if version == "dev":
        r = run(Home(), ["update"], {"ENVFUSE_HOST": URL})
        check("a local build can't update", r.returncode == 1 and "local build" in r.stderr, r)
        print("skip the rest: needs a build with a version (blood run scripts/release.blood -- stamp 0.0.1)")
        return
    if not WINDOWS:
        notices(version)
    log.clear()
    r = run(Home(), ["version"], {"ENVFUSE_HOST": URL})
    check("so does stderr not being a terminal", r.stderr == "" and log == [], (r, log))

    def copy(name="envfuse", folder="opt"):
        """An installed copy, and a link to it."""
        h = Home()
        os.makedirs(os.path.join(h.dir, folder))
        path, link = os.path.join(h.dir, folder, name + EXE), os.path.join(h.dir, "envfuse" + EXE)
        with open(BIN, "rb") as src, open(path, "wb") as dst:
            dst.write(src.read())
        os.chmod(path, 0o755)
        os.symlink(path, link)
        return h, path, link

    def update(h, link):
        return subprocess.run([link, "update"], cwd=h.dir, env=h.env({"ENVFUSE_HOST": URL, "GITHUB_ACTIONS": "true"}), capture_output=True, text=True, timeout=120)

    def holds(path, want):
        with open(path, "rb") as f:
            return f.read() == want

    with open(BIN, "rb") as f:
        old = f.read()
    h, path, link = copy()
    r = update(h, link)
    check("update replaces the program behind a link", r.returncode == 0 and holds(path, NEW_PROGRAM) and os.path.islink(link), r)
    latest[0] = version
    h, path, link = copy()
    r = update(h, link)
    check("update when already current", r.returncode == 0 and "is the latest version" in r.stdout and holds(path, old), r)
    latest[0] = "99.0.0"
    h, path, link = copy("other")
    r = update(h, link)
    check("update refuses a renamed program", r.returncode == 1 and "isn't named envfuse" in r.stderr and holds(path, old), r)
    if not WINDOWS:
        h, path, link = copy(folder="Cellar/envfuse/1.0.0/bin")
        r = update(h, link)
        check("update leaves Homebrew's copy to Homebrew", r.returncode == 1 and "brew upgrade" in r.stderr and holds(path, old), r)
    good, ASSETS["checksums.txt"] = ASSETS["checksums.txt"], b"0" * 64 + ASSETS["checksums.txt"][64:]
    h, path, link = copy()
    r = update(h, link)
    check("update stops on a bad checksum", r.returncode == 1 and "checksum mismatch" in r.stderr and holds(path, old), r)
    ASSETS["checksums.txt"] = good


def batch_files():
    """npm and friends are batch files on Windows. Arguments have to get through cmd.exe unchanged."""
    print("batch files")
    h = Home(files={"bin/args.py": "import sys, json, os\nprint(json.dumps(sys.argv[1:] + [os.environ['WHO']]))\nsys.exit(5)\n", "bin/tool.cmd": f'@"{sys.executable}" "%~dp0args.py" %*\n'})
    env = {**ENV, "PATH": os.path.join(h.dir, "bin") + os.pathsep + os.environ["PATH"]}
    words = ["run", "a b", "", "a & echo b", "%PATH%", "%", 'say "hi"', "C:\\end\\", "^|<>!", "é"]
    r = run(h, ["--", "tool", *words], env)
    check("arguments, variables and the exit code get through", r.returncode == 5 and json.loads(r.stdout or "[]") == [*words, "ENV"], r)
    r = run(h, ["--", "tool", "a\nb"], env)
    check("a line break is refused", r.returncode == 126 and r.stdout == "", r)


credentials()
cli()
setting()
updates()
if WINDOWS:
    batch_files()
print(f"{failed} failed" if failed else "all passed")
sys.exit(bool(failed))
