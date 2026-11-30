import shutil
import socket
from datetime import timedelta

from django.conf import settings
from django.db import connection
from django.utils import timezone

from .models import FileManagement, StorageSnapshot


def get_file_management():
    try:
        return FileManagement.objects.first()
    except FileManagement.DoesNotExist:
        return None


def format_bytes(num_bytes):
    value = float(num_bytes)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if value < 1024 or unit == 'TB':
            return f"{value:.2f} {unit}"
        value /= 1024


def get_database_size_bytes():
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_database_size(current_database())")
        return cursor.fetchone()[0]


def get_top_tables(limit=8):
    """[(tabela, bytes totais, linhas estimadas)] das maiores tabelas."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT s.relname, pg_total_relation_size(s.relid) AS size_bytes, c.reltuples::bigint
            FROM pg_catalog.pg_statio_user_tables s
            JOIN pg_catalog.pg_class c ON c.oid = s.relid
            ORDER BY pg_total_relation_size(s.relid) DESC
            LIMIT %s
            """,
            [limit],
        )
        return cursor.fetchall()


def get_database_composition():
    """Como o banco se divide: dados das tabelas, TOAST (valores grandes, como
    geometrias extensas), índices, e quantas tabelas existem."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COALESCE(SUM(pg_relation_size(relid)), 0),
                   COALESCE(SUM(pg_table_size(relid) - pg_relation_size(relid)), 0),
                   COALESCE(SUM(pg_indexes_size(relid)), 0),
                   COUNT(*)
            FROM pg_catalog.pg_statio_user_tables
            """
        )
        data, toast, indexes, tables = cursor.fetchone()
    return {'data': int(data), 'toast': int(toast), 'indexes': int(indexes), 'tables': int(tables)}


def get_disk_usage():
    path = getattr(settings, 'STORAGE_DISK_PATH', settings.BASE_DIR)
    usage = shutil.disk_usage(path)
    return usage.total, usage.used


def get_storage_status(percent):
    if percent >= 90:
        return 'lotado', 'Lotado'
    if percent >= 70:
        return 'quase_cheio', 'Quase cheio'
    return 'seguro', 'Seguro'


def capture_storage_snapshot():
    disk_total, disk_used = get_disk_usage()
    snapshot = StorageSnapshot.objects.create(
        database_size_bytes=get_database_size_bytes(),
        disk_used_bytes=disk_used,
        disk_total_bytes=disk_total,
        hostname=socket.gethostname(),
    )
    return snapshot


def get_or_refresh_latest_snapshot(max_age_minutes=60):
    latest = StorageSnapshot.objects.first()
    if latest is None:
        return capture_storage_snapshot()

    age = timezone.now() - latest.captured_at
    if age > timedelta(minutes=max_age_minutes):
        return capture_storage_snapshot()

    return latest


def get_snapshots_since(days, hostname=None):
    """Snapshots do período. Com `hostname`, só os da mesma máquina: rodar o
    projeto localmente grava snapshots do disco do PC, que não podem entrar
    na série do servidor."""
    since = timezone.now() - timedelta(days=days)
    qs = StorageSnapshot.objects.filter(captured_at__gte=since)
    if hostname is not None:
        qs = qs.filter(hostname=hostname)
    return list(qs.order_by('captured_at'))


def get_daily_snapshots(days=7, snapshots=None):
    """Último snapshot de cada dia do período."""
    if snapshots is None:
        snapshots = get_snapshots_since(days)

    daily = {}
    for snapshot in snapshots:
        day = timezone.localtime(snapshot.captured_at).date()
        daily[day] = snapshot

    return [daily[day] for day in sorted(daily.keys())]


def get_last_7_days_snapshots():
    return get_daily_snapshots(7)
