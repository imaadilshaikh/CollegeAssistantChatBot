


"""
extract_repository_pyqps.py - Fetch Previous Year Question Papers (PYQPs) metadata
and direct links from Jamia Hamdard Institutional Repository (DSpace REST API)
and add them to jamia_hamdard_data.csv.
"""

import csv
import json
import ssl
import urllib.request
from pathlib import Path

ROOT_COMMUNITY_ID = "af367af0-6c85-4f68-b772-d539b21b460b"
API_BASE = "https://repository.jamiahamdard.ac.in/server/api"
WEB_BASE = "https://repository.jamiahamdard.ac.in"
ROOT_DIR = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT_DIR / "data" / "jamia_hamdard_data.csv"
SSL_CTX = ssl.create_default_context()


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; JamiaHamdardBot/1.0)"})
    with urllib.request.urlopen(req, timeout=20, context=SSL_CTX) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_community_tree(comm_id: str, comm_name: str, trail: list[str]) -> list[tuple[str, str, str]]:
    """Return list of (collection_id, collection_name, school_trail) under a community."""
    collections: list[tuple[str, str, str]] = []
    try:
        cols_data = fetch_json(f"{API_BASE}/core/communities/{comm_id}/collections?size=100")
        for c in cols_data.get("_embedded", {}).get("collections", []):
            collections.append((c["id"], c["name"], " > ".join(trail)))
    except Exception:
        pass

    try:
        subs_data = fetch_json(f"{API_BASE}/core/communities/{comm_id}/subcommunities?size=100")
        for sc in subs_data.get("_embedded", {}).get("subcommunities", []):
            collections.extend(get_community_tree(sc["id"], sc["name"], trail + [sc["name"]]))
    except Exception:
        pass
    return collections


def fetch_collection_items(col_id: str, max_items: int = 80) -> list[dict]:
    items: list[dict] = []
    try:
        url = f"{API_BASE}/discover/search/objects?scope={col_id}&size={max_items}&sort=dc.date.issued,DESC"
        data = fetch_json(url)
        objs = data.get("_embedded", {}).get("searchResult", {}).get("_embedded", {}).get("objects", [])
        for obj in objs:
            idx_obj = obj.get("_embedded", {}).get("indexableObject", {})
            if idx_obj.get("type") != "item":
                continue
            meta = idx_obj.get("metadata", {})
            title = (meta.get("dc.title") or [{}])[0].get("value", idx_obj.get("name", ""))
            date = (meta.get("dc.date.issued") or [{}])[0].get("value", "")
            items.append({
                "id": idx_obj.get("id", ""),
                "title": title,
                "date": date,
                "url": f"{WEB_BASE}/items/{idx_obj.get('id', '')}",
            })
    except Exception:
        pass
    return items


def main() -> None:
    print("Fetching Jamia Hamdard PYQP repository tree...")
    root_url = f"{API_BASE}/core/communities/{ROOT_COMMUNITY_ID}/subcommunities?size=50"
    schools = fetch_json(root_url).get("_embedded", {}).get("subcommunities", [])
    print(f"Found {len(schools)} schools/centres under PYQPs.")

    all_collections: list[tuple[str, str, str]] = []
    for s in schools:
        cols = get_community_tree(s["id"], s["name"], [s["name"]])
        print(f"  - {s['name']}: {len(cols)} collections")
        all_collections.extend(cols)

    # Load existing CSV and remove any old repository rows to avoid duplicates
    with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as f:
        existing_rows = [
            r for r in csv.DictReader(f)
            if not r.get("url", "").startswith(WEB_BASE)
        ]

    next_id = max((int(r["id"]) for r in existing_rows if r["id"].isdigit()), default=len(existing_rows)) + 1
    new_rows: list[dict[str, str]] = []

    # Add an overview row for the main PYQP community
    school_summary = "\n".join(f"- {s['name']}: {WEB_BASE}/communities/{s['id']}" for s in schools)
    new_rows.append({
        "id": str(next_id),
        "category": "Previous Year Question Papers",
        "title": "Jamia Hamdard Previous Year Question Papers (PYQPs) Repository",
        "url": f"{WEB_BASE}/communities/{ROOT_COMMUNITY_ID}",
        "chunk_index": "1",
        "content": (
            "Jamia Hamdard Institutional Repository hosts Previous Year Question Papers (PYQPs) "
            f"for {len(schools)} Schools and Centres at {WEB_BASE}/communities/{ROOT_COMMUNITY_ID}:\n"
            + school_summary
        ),
        "pdf_links": "",
    })
    next_id += 1

    for col_id, col_name, trail in all_collections:
        col_url = f"{WEB_BASE}/collections/{col_id}"
        items = fetch_collection_items(col_id, max_items=40)
        lines = [
            f"Previous Year Question Papers (PYQPs) - {trail} > {col_name}",
            f"Collection Link: {col_url}",
        ]
        if items:
            lines.append(f"Available Question Papers ({len(items)} recent items):")
            for it in items[:25]:
                date_str = f" ({it['date']})" if it["date"] else ""
                lines.append(f"- {it['title']}{date_str}: {it['url']}")
        new_rows.append({
            "id": str(next_id),
            "category": "Previous Year Question Papers",
            "title": f"PYQP: {col_name} ({trail})",
            "url": col_url,
            "chunk_index": "1",
            "content": "\n".join(lines),
            "pdf_links": "",
        })
        next_id += 1

    all_rows = existing_rows + new_rows
    fieldnames = ["id", "category", "title", "url", "chunk_index", "content", "pdf_links"]
    with CSV_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"Added {len(new_rows)} PYQP repository records. Total CSV rows: {len(all_rows)}")


if __name__ == "__main__":
    main()
