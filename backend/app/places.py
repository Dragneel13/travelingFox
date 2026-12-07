from fastapi import HTTPException

from .db import connection


def search_places(query: str = "", category: str = "", limit: int = 500, tag: str = "", preferred_categories: list[str] | None = None) -> list[dict]:
    sql = """
      SELECT p.id::text AS id, p.name, p.name_local, p.category, p.latitude, p.longitude,
             p.address, p.opening_hours, p.website, p.phone,
             NULL::text AS description, COALESCE(p.tags, ARRAY[]::text[]) AS tags,
             CASE WHEN i.id IS NULL THEN NULL ELSE json_build_object(
               'url', i.image_url, 'source', i.source, 'attribution', i.attribution,
               'license', i.license, 'license_url', i.license_url
             ) END AS image
      FROM public.places p
      LEFT JOIN public.place_images i ON i.place_id = p.id AND i.is_primary
        AND i.verification_status = 'verified' AND i.verified_at IS NOT NULL
      WHERE (%s = '' OR p.name ILIKE %s OR COALESCE(p.name_local, '') ILIKE %s OR COALESCE(p.address, '') ILIKE %s)
        AND (%s = '' OR p.category = %s)
        AND (%s = '' OR COALESCE(p.tags, ARRAY[]::text[]) @> ARRAY[%s]::text[])
        AND (%s::text[] IS NULL OR p.category = ANY(%s::text[]))
      ORDER BY p.name LIMIT %s
    """
    try:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (query, f"%{query}%", f"%{query}%", f"%{query}%", category, category, tag, tag, preferred_categories, preferred_categories, limit))
            return list(cur.fetchall())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unavailable or schema not ready: {exc}") from exc


def get_places_by_ids(ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    try:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""
              SELECT p.id::text AS id, p.name, p.name_local, p.category, p.latitude, p.longitude,
                p.address,p.opening_hours,p.website,p.phone,COALESCE(p.tags,ARRAY[]::text[]) AS tags,
                CASE WHEN i.id IS NULL THEN NULL ELSE json_build_object('url',i.image_url,'source',i.source,
                  'attribution',i.attribution,'license',i.license,'license_url',i.license_url) END AS image
              FROM public.places p LEFT JOIN public.place_images i
                ON i.place_id=p.id AND i.is_primary AND i.verification_status='verified' AND i.verified_at IS NOT NULL
              WHERE p.id::text = ANY(%s)
            """, (ids,))
            found = {r["id"]: r for r in cur.fetchall()}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unavailable or schema not ready: {exc}") from exc
    if len(found) != len(set(ids)):
        raise HTTPException(status_code=404, detail="One or more selected places were not found.")
    return found


def get_place(place_id: str) -> dict:
    try:
        with connection() as conn:
            row = conn.execute("""
              SELECT p.id::text AS id,p.name,p.name_local,p.category,p.latitude,p.longitude,p.address,
                     p.opening_hours,p.website,p.phone,NULL::text AS description,
                     COALESCE(p.tags,ARRAY[]::text[]) AS tags,
                     CASE WHEN i.id IS NULL THEN NULL ELSE json_build_object(
                       'url',i.image_url,'source',i.source,'attribution',i.attribution,
                       'license',i.license,'license_url',i.license_url
                     ) END AS image
              FROM public.places p LEFT JOIN public.place_images i ON i.place_id=p.id AND i.is_primary
                AND i.verification_status='verified' AND i.verified_at IS NOT NULL
              WHERE p.id::text=%s
            """, (place_id,)).fetchone()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unavailable or migrations not applied: {exc}") from exc
    if not row:
        raise HTTPException(status_code=404, detail="Place not found.")
    return row

