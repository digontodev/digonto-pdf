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


def first(path):
    st, r = call("GET", path)
    d = r.get("data") or []
    return (d[0] if isinstance(d, list) else d) if d else None


def app_id(a):
    x = first(f"/v1/apps?filter[bundleId]=dev.digonto.{a}")
    return x["id"] if x else None


def show(tag, st, r):
    print("  ", tag, st, "" if st < 300 else json.dumps(r.get("errors", r))[:400])


AGE_NONE = ["alcoholTobaccoOrDrugUseOrReferences", "contests", "gamblingSimulated", "medicalOrTreatmentInformation",
            "profanityOrCrudeHumor", "sexualContentGraphicAndNudity", "sexualContentOrNudity", "horrorOrFearThemes",
            "matureOrSuggestiveThemes", "violenceCartoonOrFantasy", "violenceRealistic", "violenceRealisticProlongedGraphicOrSadistic"]
AGE_FALSE = ["gambling", "unrestrictedWebAccess", "lootBox", "messagingAndChat", "userGeneratedContent", "advertising",
             "parentalControls", "ageAssurance", "healthOrWellnessTopics"]

if __name__ == "__main__" and sys.argv[1] == "listing":
    meta = json.load(open(".github/apple/appstore.json"))
    for a in sys.argv[2:]:
        m = meta[a]; aid = app_id(a)
        print(a, "app", aid)
        if not aid: continue
        info = first(f"/v1/apps/{aid}/appInfos")
        st, r = call("PATCH", f"/v1/appInfos/{info['id']}", {"data": {"type": "appInfos", "id": info["id"],
            "relationships": {"primaryCategory": {"data": {"type": "appCategories", "id": m["category"]}}}}})
        show("category", st, r)
        st, r = call("GET", f"/v1/appInfos/{info['id']}/appInfoLocalizations")
        for loc in r.get("data", []):
            st2, r2 = call("PATCH", f"/v1/appInfoLocalizations/{loc['id']}", {"data": {"type": "appInfoLocalizations", "id": loc["id"],
                "attributes": {"subtitle": m["subtitle"], "privacyPolicyUrl": m["privacy"]}}})
            show("info " + loc["attributes"]["locale"], st2, r2)
        age = first(f"/v1/appInfos/{info['id']}/ageRatingDeclaration")
        if age:
            attrs = {k: "NONE" for k in AGE_NONE}
            attrs.update({k: False for k in AGE_FALSE})
            for _ in range(20):    # learn what this API version wants: unknown out, missing in, right type (No / None)
                st, r = call("PATCH", f"/v1/ageRatingDeclarations/{age['id']}", {"data": {"type": "ageRatingDeclarations", "id": age["id"], "attributes": attrs}})
                if st < 300: break
                changed = False
                done_now = set()
                for e in r.get("errors", []):
                    name = e.get("source", {}).get("pointer", "").split("/")[-1]
                    det = (e.get("detail") or "") + " " + (e.get("code") or "")
                    print("     ", name, "|", det[:160])
                    if not name or name in done_now: continue
                    done_now.add(name)
                    if "Expected a STRING" in det or "Expected one of: 'NONE'" in det:
                        if attrs.get(name) != "NONE": attrs[name] = "NONE"; changed = True
                    elif "Expected a BOOLEAN" in det:
                        if attrs.get(name) is not False: attrs[name] = False; changed = True
                    elif "REQUIRED" in det or "must provide" in det:
                        if name not in attrs: attrs[name] = False; changed = True
                    elif "not a valid" in det.lower() or "INVALID" in det:
                        if attrs.get(name) is False: attrs[name] = "NONE"; changed = True
                        elif attrs.get(name) == "NONE": attrs[name] = False; changed = True
                    elif name in attrs:
                        attrs.pop(name); changed = True
                if not changed:
                    print("   age rating", st, json.dumps(r)[:600]); break
            print("   age attributes:", ", ".join(f"{k}={v}" for k, v in sorted(attrs.items())))
            show("age rating", st, r)
        ver = first(f"/v1/apps/{aid}/appStoreVersions?filter[platform]=IOS&filter[appStoreState]=PREPARE_FOR_SUBMISSION,DEVELOPER_REJECTED,REJECTED,METADATA_REJECTED")
        if not ver:
            print("   no editable version"); continue
        b = first(f"/v1/builds?filter[app]={aid}&filter[processingState]=VALID&sort=-uploadedDate&limit=1&include=preReleaseVersion")
        st, r = call("GET", f"/v1/builds?filter[app]={aid}&filter[processingState]=VALID&sort=-uploadedDate&limit=1&include=preReleaseVersion")
        vs = None
        for inc in r.get("included", []):
            if inc["type"] == "preReleaseVersions": vs = inc["attributes"]["version"]
        attrs = {"copyright": "2026 Razaur Rahman (Digonto)"}
        if vs: attrs["versionString"] = vs
        st, r = call("PATCH", f"/v1/appStoreVersions/{ver['id']}", {"data": {"type": "appStoreVersions", "id": ver["id"], "attributes": attrs}})
        show(f"version {vs}", st, r)
        if b:
            st, r = call("PATCH", f"/v1/appStoreVersions/{ver['id']}/relationships/build", {"data": {"type": "builds", "id": b["id"]}})
            show("build " + b["attributes"].get("version", ""), st, r)
        st, r = call("GET", f"/v1/appStoreVersions/{ver['id']}/appStoreVersionLocalizations")
        for loc in r.get("data", []):
            st2, r2 = call("PATCH", f"/v1/appStoreVersionLocalizations/{loc['id']}", {"data": {"type": "appStoreVersionLocalizations", "id": loc["id"],
                "attributes": {"description": m["description"], "keywords": m["keywords"], "supportUrl": m["support"],
                               "marketingUrl": m["marketing"], "promotionalText": m["promo"]}}})
            show("texts " + loc["attributes"]["locale"], st2, r2)
        # App Review contact (Razaur 25 Dec 2026): only Apple sees it
        rv = {"contactFirstName": "Razaur", "contactLastName": "Rahman", "contactPhone": "+4915228569918",
              "contactEmail": "digontodev@proton.me", "demoAccountRequired": False,
              "notes": "Free app, no account, no sign-in, works offline. Nothing is collected."}
        st, r = call("GET", f"/v1/appStoreVersions/{ver['id']}/appStoreReviewDetail")
        if st < 300 and r.get("data"):
            rid = r["data"]["id"]
            st, r = call("PATCH", f"/v1/appStoreReviewDetails/{rid}", {"data": {"type": "appStoreReviewDetails", "id": rid, "attributes": rv}})
        else:
            st, r = call("POST", "/v1/appStoreReviewDetails", {"data": {"type": "appStoreReviewDetails", "attributes": rv,
                "relationships": {"appStoreVersion": {"data": {"type": "appStoreVersions", "id": ver["id"]}}}}})
        show("review contact", st, r)
        # free in every country
        pp = first(f"/v1/apps/{aid}/appPricePoints?filter[territory]=USA&limit=1")
        if pp:
            st, r = call("POST", "/v1/appPriceSchedules", {"data": {"type": "appPriceSchedules",
                "relationships": {"app": {"data": {"type": "apps", "id": aid}},
                                  "baseTerritory": {"data": {"type": "territories", "id": "USA"}},
                                  "manualPrices": {"data": [{"type": "appPrices", "id": "${p0}"}]}}},
                "included": [{"type": "appPrices", "id": "${p0}", "attributes": {"startDate": None},
                              "relationships": {"appPricePoint": {"data": {"type": "appPricePoints", "id": pp["id"]}}}}]})
            show("price free (" + pp["attributes"].get("customerPrice", "?") + ")", st, r)

if __name__ == "__main__" and sys.argv[1] == "screens":
    # screens <app> <dir>: upload <dir>/iphone-*.png and <dir>/ipad-*.png to the version being prepared (replaces old ones)
    import hashlib, glob, urllib.request as U
    a, d = sys.argv[2], sys.argv[3]
    aid = app_id(a)
    ver = first(f"/v1/apps/{aid}/appStoreVersions?filter[platform]=IOS&filter[appStoreState]=PREPARE_FOR_SUBMISSION,DEVELOPER_REJECTED,REJECTED,METADATA_REJECTED")
    st, r = call("GET", f"/v1/appStoreVersions/{ver['id']}/appStoreVersionLocalizations")
    for loc in r.get("data", []):
        st, sets = call("GET", f"/v1/appStoreVersionLocalizations/{loc['id']}/appScreenshotSets")
        have = {s["attributes"]["screenshotDisplayType"]: s["id"] for s in sets.get("data", [])}
        def png_size(f):
            h = open(f, "rb").read(24)
            return int.from_bytes(h[16:20], "big"), int.from_bytes(h[20:24], "big")
        iph = sorted(glob.glob(os.path.join(d, "iphone-*.png")))
        # the display type must match the picture size: 6.5" (1242x2688, 1284x2778) or 6.7"/6.9" (1290x2796, 1320x2868)
        ik = "APP_IPHONE_67"
        if iph and png_size(iph[0])[0] in (1242, 1284):
            ik = "APP_IPHONE_65"
        for wrong in ("APP_IPHONE_65", "APP_IPHONE_67"):
            if wrong != ik and wrong in have and iph:
                show("remove set " + wrong, *call("DELETE", f"/v1/appScreenshotSets/{have.pop(wrong)}"))
        for kind, pat in ((ik, "iphone-*.png"), ("APP_IPAD_PRO_3GEN_129", "ipad-*.png")):
            files = sorted(glob.glob(os.path.join(d, pat)))
            if not files: continue
            sid = have.get(kind)
            if sid:
                st, old = call("GET", f"/v1/appScreenshotSets/{sid}/appScreenshots")
                for o in old.get("data", []): call("DELETE", f"/v1/appScreenshots/{o['id']}")
            else:
                st, ns = call("POST", "/v1/appScreenshotSets", {"data": {"type": "appScreenshotSets", "attributes": {"screenshotDisplayType": kind},
                    "relationships": {"appStoreVersionLocalization": {"data": {"type": "appStoreVersionLocalizations", "id": loc["id"]}}}}})
                show("set " + kind, st, ns)
                if st >= 300: continue
                sid = ns["data"]["id"]
            for f in files:
                blob = open(f, "rb").read()
                st, sc = call("POST", "/v1/appScreenshots", {"data": {"type": "appScreenshots", "attributes": {"fileName": os.path.basename(f), "fileSize": len(blob)},
                    "relationships": {"appScreenshotSet": {"data": {"type": "appScreenshotSets", "id": sid}}}}})
                if st >= 300: show("screenshot", st, sc); continue
                for op in sc["data"]["attributes"]["uploadOperations"]:
                    req = U.Request(op["url"], method=op["method"], data=blob[op["offset"]:op["offset"] + op["length"]],
                                    headers={h["name"]: h["value"] for h in op["requestHeaders"]})
                    U.urlopen(req).read()
                st, done = call("PATCH", f"/v1/appScreenshots/{sc['data']['id']}", {"data": {"type": "appScreenshots", "id": sc["data"]["id"],
                    "attributes": {"uploaded": True, "sourceFileChecksum": hashlib.md5(blob).hexdigest()}}})
                show(f"{kind} {os.path.basename(f)}", st, done)


if __name__ == "__main__" and sys.argv[1] == "submit":
    # submit <apps>: send the prepared version of each app to App Review (Razaur said yes, 25 Dec 2026)
    for a in sys.argv[2:]:
        print("==", a)
        aid = app_id(a)
        ver = first(f"/v1/apps/{aid}/appStoreVersions?filter[platform]=IOS&filter[appStoreState]=PREPARE_FOR_SUBMISSION,DEVELOPER_REJECTED,REJECTED,METADATA_REJECTED")
        if not ver:
            print("   nothing to submit (already in review or live?)"); continue
        show("content rights", *call("PATCH", f"/v1/apps/{aid}", {"data": {"type": "apps", "id": aid,
             "attributes": {"contentRightsDeclaration": "DOES_NOT_USE_THIRD_PARTY_CONTENT"}}}))
        show("release after approval", *call("PATCH", f"/v1/appStoreVersions/{ver['id']}", {"data": {"type": "appStoreVersions",
             "id": ver["id"], "attributes": {"releaseType": "AFTER_APPROVAL"}}}))
        # screenshots must be processed
        st, r = call("GET", f"/v1/appStoreVersions/{ver['id']}/appStoreVersionLocalizations")
        for loc in r.get("data", []):
            st, sets = call("GET", f"/v1/appStoreVersionLocalizations/{loc['id']}/appScreenshotSets?include=appScreenshots")
            for inc in sets.get("included", []):
                ds = (inc["attributes"].get("assetDeliveryState") or {}).get("state")
                print("   screenshot", inc["attributes"].get("fileName"), ds)
        st, sub = call("POST", "/v1/reviewSubmissions", {"data": {"type": "reviewSubmissions", "attributes": {"platform": "IOS"},
                       "relationships": {"app": {"data": {"type": "apps", "id": aid}}}}})
        if st >= 300:
            # an open submission may exist already: reuse it
            st2, ex = call("GET", f"/v1/reviewSubmissions?filter[app]={aid}&filter[state]=READY_FOR_REVIEW&limit=1")
            if not ex.get("data"):
                show("review submission", st, sub); continue
            sub = {"data": ex["data"][0]}
        sid = sub["data"]["id"]
        show("add version", *call("POST", "/v1/reviewSubmissionItems", {"data": {"type": "reviewSubmissionItems",
             "relationships": {"reviewSubmission": {"data": {"type": "reviewSubmissions", "id": sid}},
                               "appStoreVersion": {"data": {"type": "appStoreVersions", "id": ver["id"]}}}}}))
        show("SUBMITTED for review", *call("PATCH", f"/v1/reviewSubmissions/{sid}", {"data": {"type": "reviewSubmissions",
             "id": sid, "attributes": {"submitted": True}}}))
