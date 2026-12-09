"""
scripts/seed_demo_data.py - Populates DynamoDB with realistic demo data for PRE and DEV.

Usage:
    python scripts/seed_demo_data.py --env dev --reset
    python scripts/seed_demo_data.py --env pre --reset --club almas_inquietas
"""
import argparse
import os
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import boto3

# Demo Athletes (Spanish names representing a vibrant endurance club)
DEMO_ATHLETES = [
    {"id": "i_demo_01", "name": "Daniel Fernández", "token": "tok_demo_01"},
    {"id": "i_demo_02", "name": "Lucía Martínez", "token": "tok_demo_02"},
    {"id": "i_demo_03", "name": "Carlos Navarro", "token": "tok_demo_03"},
    {"id": "i_demo_04", "name": "Elena Gómez", "token": "tok_demo_04"},
    {"id": "i_demo_05", "name": "Marcos Serrano", "token": "tok_demo_05"},
    {"id": "i_demo_06", "name": "Sofía Morales", "token": "tok_demo_06"},
    {"id": "i_demo_07", "name": "Javier Vidal", "token": "tok_demo_07"},
    {"id": "i_demo_08", "name": "Paula Romero", "token": "tok_demo_08"},
    {"id": "i_demo_09", "name": "David Alarcón", "token": "tok_demo_09"},
    {"id": "i_demo_10", "name": "Andrea Castillo", "token": "tok_demo_10"},
    {"id": "i_demo_11", "name": "Roberto Molina", "token": "tok_demo_11"},
    {"id": "i_demo_12", "name": "Marta Benítez", "token": "tok_demo_12"},
]

# Curated activities template across the past 7 days (days_ago in 0..6)
# Distribution: Runs (tempo, long, intervals), Rides (gran fondo, morning spin), Swims, Hikes
ACTIVITY_TEMPLATES = [
    # Daniel Fernández
    ("i_demo_01", "Tirada larga de domingo por Collserola", "Run", 21.2, 7200, 380, 0),
    ("i_demo_01", "Series 6x1000m pista", "Run", 11.5, 3300, 25, 1),
    ("i_demo_01", "Salida ciclista carretera El Garraf", "Ride", 75.4, 9800, 850, 3),
    ("i_demo_01", "Rodaje regenerativo matutino", "Run", 8.2, 2700, 60, 4),
    ("i_demo_01", "Subida ciclista a Montserrat", "Ride", 82.0, 11200, 1200, 6),

    # Lucía Martínez
    ("i_demo_02", "Gravel bike por pistas del Penedès", "Ride", 68.5, 9200, 620, 0),
    ("i_demo_02", "Entreno de natación técnica 2500m", "Swim", 2.5, 2800, 0, 1),
    ("i_demo_02", "Rodaje continuo a ritmo maratón", "Run", 16.0, 4800, 110, 3),
    ("i_demo_02", "Salida grupal sábado carretera", "Ride", 94.2, 12400, 950, 4),
    ("i_demo_02", "Trail running subida La Mola", "Run", 14.8, 5400, 710, 6),

    # Carlos Navarro
    ("i_demo_03", "Gran Fondo puertos de montaña", "Ride", 112.5, 14600, 1650, 0),
    ("i_demo_03", "Rodaje suave recuperación", "Ride", 35.0, 4500, 150, 2),
    ("i_demo_03", "Contrarreloj llana de prueba", "Ride", 42.0, 4200, 180, 4),
    ("i_demo_03", "Gravel tarde otoñal", "Ride", 55.4, 7600, 490, 6),

    # Elena Gómez
    ("i_demo_04", "Media Maratón preparatoria", "Run", 21.1, 5900, 130, 1),
    ("i_demo_04", "Fartlek cambios de ritmo", "Run", 12.4, 3500, 90, 2),
    ("i_demo_04", "Natación aguas abiertas", "Swim", 3.0, 3200, 0, 4),
    ("i_demo_04", "Rodaje suave en ayunas", "Run", 10.0, 3100, 75, 5),

    # Marcos Serrano
    ("i_demo_05", "Ruta BTT trialeras y senderos", "Ride", 44.0, 7800, 890, 1),
    ("i_demo_05", "Senderismo activo con desnivel", "Hike", 15.5, 9600, 650, 3),
    ("i_demo_05", "Salida carretera ritmo alegre", "Ride", 62.0, 8100, 540, 4),
    ("i_demo_05", "BTT nocturna entre semana", "Ride", 31.5, 5200, 410, 6),

    # Sofía Morales
    ("i_demo_06", "Tirada larga 28km fondo", "Run", 28.0, 8800, 220, 1),
    ("i_demo_06", "Entreno de cuestas explosivas", "Run", 9.5, 3200, 290, 3),
    ("i_demo_06", "Rodaje ritmo vivo progresivo", "Run", 15.2, 4400, 120, 5),
    ("i_demo_06", "Series cortas 10x400m", "Run", 8.8, 2600, 30, 6),

    # Javier Vidal
    ("i_demo_07", "Circuito carretera Costa Brava", "Ride", 88.0, 11500, 920, 0),
    ("i_demo_07", "Sesión de series en subida", "Ride", 48.0, 6600, 780, 2),
    ("i_demo_07", "Paseo activo y caminata", "Walk", 6.5, 4200, 50, 5),

    # Paula Romero
    ("i_demo_08", "Entrenamiento natación series 100m", "Swim", 2.2, 2500, 0, 1),
    ("i_demo_08", "Rodaje cómodo matinal", "Run", 11.0, 3600, 80, 2),
    ("i_demo_08", "Travesía natación fin de semana", "Swim", 3.8, 4100, 0, 4),
    ("i_demo_08", "Carrera continua ritmo fácil", "Run", 13.5, 4300, 95, 6),

    # David Alarcón
    ("i_demo_09", "Ultra Trail tramo técnico", "Run", 32.4, 14200, 1450, 1),
    ("i_demo_09", "Caminata de altura Pirineos", "Hike", 18.0, 13800, 980, 4),
    ("i_demo_09", "Carrera regenerativa", "Run", 7.5, 2600, 40, 6),

    # Andrea Castillo
    ("i_demo_10", "Salida cicloturista tranquila", "Ride", 52.0, 7200, 410, 2),
    ("i_demo_10", "Rodaje por el paseo marítimo", "Run", 10.2, 3300, 15, 3),
    ("i_demo_10", "Gravel descubriendo caminos", "Ride", 41.5, 6100, 320, 5),

    # Roberto Molina
    ("i_demo_11", "Tirada media con cambios", "Run", 17.5, 5200, 140, 2),
    ("i_demo_11", "Rodaje suave en parque", "Run", 8.0, 2550, 30, 5),
    ("i_demo_11", "Salida BTT dominguera", "Ride", 38.0, 6400, 510, 6),

    # Marta Benítez
    ("i_demo_12", "Ciclismo carretera llano", "Ride", 65.0, 8400, 280, 1),
    ("i_demo_12", "Series 5x2000m ritmo 10k", "Run", 14.0, 4100, 60, 4),
    ("i_demo_12", "Sesión de piscina recuperación", "Swim", 1.8, 2100, 0, 6),
]

ALLOWED_SEED_ENVS = frozenset({"dev", "pre"})


def _validate_non_prod_table(table_name: str, label: str) -> str:
    """Validate that a target DynamoDB table name is non-empty and never targets prod."""
    cleaned = (table_name or "").strip()
    if not cleaned:
        raise ValueError(f"Empty {label} table name is not allowed.")
    if "prod" in cleaned.lower():
        raise ValueError(
            f"CRITICAL SAFETY ERROR: Refusing to seed or reset production table '{cleaned}'."
        )
    return cleaned


def get_tables(env: str):
    """Resolve non-production DynamoDB Table resources based on environment."""
    target_env = (env or "").strip().lower()
    if target_env not in ALLOWED_SEED_ENVS:
        raise ValueError(
            f"CRITICAL SAFETY ERROR: Environment '{env}' is not in allowed non-prod allowlist {sorted(ALLOWED_SEED_ENVS)}."
        )

    suffix = "PRE" if target_env == "pre" else "DEV"
    athletes_table_name = _validate_non_prod_table(
        os.environ.get("ATHLETES_TABLE_NAME") or f"ATHLETES_{suffix}",
        "ATHLETES",
    )
    activities_table_name = _validate_non_prod_table(
        os.environ.get("ACTIVITIES_TABLE_NAME") or f"ACTIVITIES_{suffix}",
        "ACTIVITIES",
    )

    region = os.environ.get("AWS_REGION", "eu-north-1")
    dynamodb = boto3.resource("dynamodb", region_name=region)
    return dynamodb.Table(athletes_table_name), dynamodb.Table(activities_table_name)


def truncate_table(table, key_name: str):
    """Scans and deletes all items from a table."""
    scan = table.scan()
    with table.batch_writer() as batch:
        for item in scan.get("Items", []):
            batch.delete_item(Key={key_name: item[key_name]})

    while "LastEvaluatedKey" in scan:
        scan = table.scan(ExclusiveStartKey=scan["LastEvaluatedKey"])
        with table.batch_writer() as batch:
            for item in scan.get("Items", []):
                batch.delete_item(Key={key_name: item[key_name]})


def seed(env: str = "dev", reset: bool = False, club: str = "almas_inquietas") -> dict:
    """
    Seeds athletes and activities into target environment.
    Returns summary stats dict.
    """
    athletes_table, activities_table = get_tables(env)

    if reset:
        print(f"🧹 Resetting tables for {env.strip().upper()}...")
        truncate_table(athletes_table, "athlete_id")
        truncate_table(activities_table, "activity_id")
        print("   Tables wiped successfully.")

    athlete_map = {a["id"]: a["name"] for a in DEMO_ATHLETES}

    # Seed athletes
    print(f"👥 Seeding {len(DEMO_ATHLETES)} athletes into {athletes_table.name}...")
    now_iso = datetime.now(timezone.utc).isoformat()
    with athletes_table.batch_writer() as batch:
        for a in DEMO_ATHLETES:
            batch.put_item(
                Item={
                    "athlete_id": a["id"],
                    "intervals_username": f"intervals_{a['id']}",
                    "name": a["name"],
                    "access_token": a["token"],
                    "clubs": [club],
                    "updated_at": now_iso,
                }
            )

    # Seed activities + GSI projections + materialized club/athlete summaries
    print(f"🏃 Seeding {len(ACTIVITY_TEMPLATES)} activities into {activities_table.name}...")
    base_time = datetime.now(timezone.utc)
    total_km_dec = Decimal("0.00")
    clean_club = (club or "").strip()
    clubs_list = [clean_club] if clean_club else []
    scopes = ("__ALL__", clean_club) if clean_club else ("__ALL__",)
    athlete_stats: dict[str, dict] = {}

    with activities_table.batch_writer() as batch:
        for idx, (ath_id, title, act_type, km, time_s, elev, days_ago) in enumerate(ACTIVITY_TEMPLATES, 1):
            bounded_days = days_ago % 7
            hours_offset = (idx % 6) + 1
            minutes_offset = (idx * 7) % 60
            act_date = (
                base_time - timedelta(days=bounded_days, hours=hours_offset, minutes=minutes_offset)
            ).strftime("%Y-%m-%dT%H:%M:%S")
            act_id = f"demo_act_{idx:04d}"
            dist_decimal = Decimal(str(round(km, 2)))
            total_km_dec += dist_decimal
            athlete_name = athlete_map.get(ath_id, "Unknown")
            gsi_sk = f"{act_date}Z#{act_id}"

            batch.put_item(
                Item={
                    "activity_id": act_id,
                    "athlete_id": ath_id,
                    "athlete": athlete_name,
                    "clubs": clubs_list,
                    "title": title,
                    "type": act_type,
                    "sport_type": act_type,
                    "distance_km": dist_decimal,
                    "moving_time_seconds": int(time_s),
                    "total_elevation_gain": Decimal(str(elev)),
                    "start_date": act_date,
                    "item_type": "ACTIVITY",
                    "gsi_pk": "CLUB#__ALL__",
                    "gsi_sk": gsi_sk,
                }
            )

            if clean_club:
                batch.put_item(
                    Item={
                        "activity_id": f"CLUB#{clean_club}#ACT#{act_id}",
                        "source_activity_id": act_id,
                        "item_type": "CLUB_ACTIVITY",
                        "club_id": clean_club,
                        "gsi_pk": f"CLUB#{clean_club}",
                        "gsi_sk": gsi_sk,
                        "athlete_id": ath_id,
                        "athlete": athlete_name,
                        "clubs": clubs_list,
                        "title": title,
                        "type": act_type,
                        "sport_type": act_type,
                        "distance_km": dist_decimal,
                        "moving_time_seconds": int(time_s),
                        "start_date": act_date,
                    }
                )

            has_name = bool(athlete_name and athlete_name != "Unknown")
            stat = athlete_stats.get(ath_id)
            if stat is None:
                athlete_stats[ath_id] = {
                    "current_km": dist_decimal,
                    "activity_count": 1,
                    "latest_key": gsi_sk,
                    "last_increment": dist_decimal,
                    "latest_name": athlete_name if has_name else "Unknown",
                    "latest_named_key": gsi_sk if has_name else "",
                }
            else:
                stat["current_km"] += dist_decimal
                stat["activity_count"] += 1
                if gsi_sk > stat["latest_key"]:
                    stat["latest_key"] = gsi_sk
                    stat["last_increment"] = dist_decimal
                if has_name and gsi_sk > stat["latest_named_key"]:
                    stat["latest_named_key"] = gsi_sk
                    stat["latest_name"] = athlete_name

        for scope in scopes:
            batch.put_item(
                Item={
                    "activity_id": f"SUMMARY#CLUB#{scope}",
                    "item_type": "CLUB_SUMMARY",
                    "club_scope": scope,
                    "total_km": total_km_dec,
                    "total_activities": len(ACTIVITY_TEMPLATES),
                    "updated_at": now_iso,
                }
            )
            for ath_id, stat in athlete_stats.items():
                batch.put_item(
                    Item={
                        "activity_id": f"ATHSTATS#{scope}#{ath_id}",
                        "item_type": "ATHLETE_SUMMARY",
                        "club_scope": scope,
                        "athlete_id": ath_id,
                        "gsi_pk": f"ATHSTATS#{scope}",
                        "gsi_sk": ath_id,
                        "current_km": stat["current_km"],
                        "activity_count": stat["activity_count"],
                        "latest_key": stat["latest_key"],
                        "last_increment": stat["last_increment"],
                        "latest_name": stat["latest_name"],
                        "latest_named_key": stat["latest_named_key"],
                        "updated_at": now_iso,
                    }
                )

    total_km = float(total_km_dec)
    print(f"✨ Successfully seeded {len(DEMO_ATHLETES)} athletes and {len(ACTIVITY_TEMPLATES)} activities ({total_km:.1f} total km).")
    return {
        "athletes_count": len(DEMO_ATHLETES),
        "activities_count": len(ACTIVITY_TEMPLATES),
        "total_km": round(total_km, 2),
    }


def main():
    parser = argparse.ArgumentParser(description="Seed demo data for PRE or DEV environments")
    parser.add_argument("--env", default="dev", choices=["dev", "pre"], help="Target environment")
    parser.add_argument("--club", default="almas_inquietas", help="Club ID to associate athletes and activities")
    parser.add_argument("--reset", action="store_true", help="Wipe target environment tables before seeding")

    args = parser.parse_args()
    try:
        seed(env=args.env, reset=args.reset, club=args.club)
    except ValueError as err:
        print(f"❌ {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
