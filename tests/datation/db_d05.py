"""Recherche D05 via Tortoise et asyncpg dans le conteneur de run_db_tests.sh."""
import asyncio
import json
import runpy
import socket
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from tortoise import Tortoise


async def relay(listener, container):
    # Le conteneur reste sans réseau ni montage. Relier une seule connexion Unix
    # au socket de PostgreSQL avec le Perl fourni par l'image Debian postgres:15.
    script = r"""
        my $db = IO::Socket::UNIX->new(Peer => '/var/run/postgresql/.s.PGSQL.5432') or die $!;
        my $pid = fork // die $!;
        if (!$pid) { copy(\*STDIN, $db); shutdown $db, 1; exit }
        copy($db, \*STDOUT);
        kill 'TERM', $pid;
        waitpid $pid, 0;
    """
    client, _ = await asyncio.get_running_loop().sock_accept(listener)
    with client:
        client.setblocking(True)
        process = await asyncio.create_subprocess_exec(
            "docker", "exec", "-i", container, "perl", "-MIO::Socket::UNIX", "-MFile::Copy",
            "-e", script, stdin=client, stdout=client,
        )
    status = await process.wait()
    assert status == 0


def load_service(directory):
    # Ne charger ni la configuration de l'application, ni ses modèles locaux.
    # Les fonctions exécutent leurs requêtes sur le véritable client Tortoise.
    initialized = False

    async def init():
        nonlocal initialized
        if initialized:
            return
        connection = {
            "engine": "tortoise.backends.asyncpg",
            "credentials": {
                "host": directory, "database": "postgres", "user": "postgres",
                "maxsize": 1, "ssl": False,
                "server_settings": {"role": "pytune_readonly", "default_transaction_read_only": "on"},
            },
        }
        await Tortoise.init(config={"connections": {"default": connection}, "apps": {}})
        initialized = True

    with patch.dict(sys.modules, {
        "pytune_data": Mock(),
        "pytune_data.db": Mock(init=init, ensure_db_initialized=lambda f: f),
        "pytune_data.models": Mock(),
        "pytune_data.schemas": Mock(),
    }):
        return runpy.run_path("pytune_data/piano_data_service.py")


async def measure(search, conn):
    # Rejouer le SQL et les paramètres réellement envoyés, sans recopier la requête.
    with patch.object(conn, "execute_query", wraps=conn.execute_query) as execute:
        rows = await search("Solivane", None)
        sql, params = execute.await_args.args
    assert len(rows) == len({row["normalized_name"] for row in rows}) == 10
    times = []
    for _ in range(5):
        _, plan = await conn.execute_query("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, params)
        times.append(json.loads(plan[0][0])[0]["Execution Time"])
    print(f"D05 {search.__name__} sur 8 000 fabricants (ms) : {times}")
    assert max(times) < 50


async def check(service):
    brands = await service["get_all_normalized_brands"]()
    assert [b for b in brands if b.startswith("Veloria")] == [
        "Veloria A", "Veloria D", "Veloria E", "Veloria F",
    ]
    assert "Celomire" in brands and not any(b.startswith("Fictif ") for b in brands)

    conn = Tortoise.get_connection("default")
    _, count = await conn.execute_query("SELECT count(*) FROM manufacturer")
    assert count[0][0] == 8000
    _, complete = await conn.execute_query("SELECT * FROM manufacturer WHERE company = 'Veloria C'")
    for name in ("search_manufacturer", "search_manufacturer_full"):
        search = service[name]
        # À score égal : historique avec série, autres historiques par id,
        # puis ref_2017 avec série et enfin les autres ref_2017 par id.
        for email, expected in [
            (None, "FADCBG"),
            ("autre@example.test", "FADCBG"),
            ("prive@example.test", "FADECBG"),
        ]:
            rows = await search("Véloria", email)
            assert [r["normalized_name"] for r in rows] == [f"Veloria {c}" for c in expected]
            assert rows[1]["company"] == "Véloria A"  # historique, même sans série
        # Le filtrage précède le dédoublonnage, même en présence d'un homonyme privé.
        public = await search("Sombriva", "autre@example.test")
        private = await search("Sombriva", "prive@example.test")
        assert [r["company"] for r in public] == ["Sombriva"]
        assert [r["company"] for r in private] == ["Sómbriva"]
        first = (await search("Veloria C", None))[0]  # score avant origine
        if name == "search_manufacturer":
            assert dict(first) == dict(complete[0])
        else:
            assert first == {
                "id": complete[0]["id"], "company": "Veloria C", "normalized_name": "Veloria C",
                "place": "Cité fictive", "country": "XX", "score": 1.0,
            }
        await measure(search, conn)

    _, mode = await conn.execute_query("SELECT current_user, current_setting('transaction_read_only')")
    assert tuple(mode[0]) == ("pytune_readonly", "on")
    _, duplicates = await conn.execute_query(Path("tools/datation/llm_duplicates.sql").read_text())
    assert [(r["company"], r["model_count"], r["piano_count"]) for r in duplicates] == [
        ("Celomire", 2, 3), ("Orphilia", 0, 0),
    ]
    assert all(r["id"] and r["created_at"] for r in duplicates)


async def main(container):
    with tempfile.TemporaryDirectory() as directory, socket.socket(socket.AF_UNIX) as listener:
        listener.bind(f"{directory}/.s.PGSQL.5432")
        listener.listen(1)
        listener.setblocking(False)
        async with asyncio.timeout(30), asyncio.TaskGroup() as tasks:
            tasks.create_task(relay(listener, container))
            try:
                await check(load_service(directory))
            finally:
                await Tortoise.close_connections()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
