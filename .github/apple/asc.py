"""Small App Store Connect API helper for the Digonto CI (key from GitHub secrets, never printed)."""
import json, os, sys, time, urllib.request, urllib.error
import jwt  # PyJWT

def token():
    key = os.environ["APPSTORE_KEY_P8"]
    now = int(time.time())
    return jwt.encode({"iss": os.environ["APPSTORE_ISSUER_ID"], "iat": now, "exp": now + 1000, "aud": "appstoreconnect-v1"},
                      key, algorithm="ES256", headers={"kid": os.environ["APPSTORE_KEY_ID"], "typ": "JWT"})

def call(method, path, body=None):
    req = urllib.request.Request("https://api.appstoreconnect.apple.com" + path, method=method,
                                 data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")

if __name__ == "__main__" and sys.argv[1] == "bundle-ids":
    apps = sys.argv[2:]
    st, have = call("GET", "/v1/bundleIds?limit=200&fields[bundleIds]=identifier,name")
    print("list", st)
    existing = {d["attributes"]["identifier"] for d in have.get("data", [])}
    for a in apps:
        ident = "dev.digonto." + a
        if ident in existing:
            print(ident, "already there"); continue
        st, r = call("POST", "/v1/bundleIds", {"data": {"type": "bundleIds", "attributes": {
            "identifier": ident, "name": "Digonto " + (a.upper() if a in ("pdf", "qr", "ssh") else a.capitalize()), "platform": "IOS"}}})
        print(ident, st, "" if st == 201 else json.dumps(r.get("errors", r))[:300])

if __name__ == "__main__" and sys.argv[1] == "testers":
    # internal group "Digonto team" (sees every build) in each app, with the given App Store Connect user as tester
    email, first, last = sys.argv[2], sys.argv[3], sys.argv[4]
    for a in sys.argv[5:]:
        st, r = call("GET", f"/v1/apps?filter[bundleId]=dev.digonto.{a}")
        if not r.get("data"):
            print(a, "app not found", st); continue
        app = r["data"][0]["id"]
        st, g = call("GET", f"/v1/apps/{app}/betaGroups?limit=50")
        grp = next((x["id"] for x in g.get("data", []) if x["attributes"]["name"] == "Digonto team"), None)
        if not grp:
            st, g = call("POST", "/v1/betaGroups", {"data": {"type": "betaGroups",
                "attributes": {"name": "Digonto team", "isInternalGroup": True, "hasAccessToAllBuilds": True},
                "relationships": {"app": {"data": {"type": "apps", "id": app}}}}})
            if st != 201:
                print(a, "group", st, json.dumps(g.get("errors", g))[:300]); continue
            grp = g["data"]["id"]
        st, t = call("POST", "/v1/betaTesters", {"data": {"type": "betaTesters",
            "attributes": {"email": email, "firstName": first, "lastName": last},
            "relationships": {"betaGroups": {"data": [{"type": "betaGroups", "id": grp}]}}}})
        print(a, "tester", st, "" if st in (201, 409) else json.dumps(t.get("errors", t))[:300])
