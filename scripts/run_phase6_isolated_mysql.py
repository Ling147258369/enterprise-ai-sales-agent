"""Run a command with a disposable, loopback-only MySQL 8.0.37 test schema."""
import argparse
import os
from pathlib import Path
import secrets
import socket
import tempfile
import subprocess
import sys
import time

import pymysql

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--mysqld", type=Path,
                    default=Path(r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe"))
parser.add_argument("command", nargs=argparse.REMAINDER, help="Python arguments after --")
args = parser.parse_args()
command = args.command[1:] if args.command[:1] == ["--"] else args.command
if not args.mysqld.is_file() or not command:
    parser.error("Provide a MySQL server binary and Python arguments")
root = Path(__file__).resolve().parents[1]
mysqld = args.mysqld.resolve()
basedir = mysqld.parents[1]
base_work = (root / "data").resolve()
if base_work.parent != root or base_work.name != "data":
    parser.error("The scratch directory must be inside the workspace")
base_work.mkdir(exist_ok=True)
scratch = tempfile.TemporaryDirectory(prefix="phase6-mysql-", dir=base_work)
data = Path(scratch.name).resolve()
if data.parent != base_work:
    raise SystemExit("Unexpected isolated data directory")
backend = root / "backend"
subprocess.run(
    [str(mysqld), "--no-defaults", "--initialize-insecure",
     f"--basedir={basedir}", f"--datadir={data}", "--log-error=bootstrap.err"],
    check=True, creationflags=subprocess.CREATE_NO_WINDOW,
)
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
root_pass, test_pass, dev_pass, migration_pass = [secrets.token_hex(24) for _ in range(4)]
init = data / "bootstrap.local.sql"
init.write_text(
    f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{root_pass}';\n"
    "CREATE DATABASE IF NOT EXISTS sales_copilot CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;\n"
    "CREATE DATABASE IF NOT EXISTS sales_copilot_test CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;\n"
    "CREATE USER IF NOT EXISTS 'crm_test'@'127.0.0.1';\n"
    "CREATE USER IF NOT EXISTS 'crm_dev'@'127.0.0.1';\n"
    "CREATE USER IF NOT EXISTS 'crm_migrate'@'127.0.0.1';\n"
    f"ALTER USER 'crm_test'@'127.0.0.1' IDENTIFIED BY '{test_pass}';\n"
    f"ALTER USER 'crm_dev'@'127.0.0.1' IDENTIFIED BY '{dev_pass}';\n"
    f"ALTER USER 'crm_migrate'@'127.0.0.1' IDENTIFIED BY '{migration_pass}';\n"
    "GRANT ALL ON sales_copilot_test.* TO 'crm_test'@'127.0.0.1';\n"
    "GRANT SELECT,INSERT,UPDATE ON sales_copilot.* TO 'crm_dev'@'127.0.0.1';\n"
    "GRANT ALL ON sales_copilot.* TO 'crm_migrate'@'127.0.0.1';\n",
    encoding="ascii",
)
process = subprocess.Popen(
    [str(mysqld), "--no-defaults", f"--basedir={basedir}",
     f"--datadir={data}", "--bind-address=127.0.0.1", f"--port={port}", "--mysqlx=OFF",
     f"--init-file={init}", "--log-error=phase6.err"],
    creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
def url(user, password, schema):
    return f"mysql+pymysql://{user}:{password}@127.0.0.1:{port}/{schema}?charset=utf8mb4"

env = {
    **os.environ,
    "TEST_DATABASE_URL": url("crm_test", test_pass, "sales_copilot_test"),
    "DATABASE_URL": url("crm_dev", dev_pass, "sales_copilot"),
    "MIGRATION_DATABASE_URL": url("crm_migrate", migration_pass, "sales_copilot"),
    "SESSION_SECRET": secrets.token_hex(32), "DEMO_PASSWORD": secrets.token_hex(20),
}
try:
    for _ in range(72):
        if process.poll() is not None:
            raise SystemExit("Isolated mysqld stopped before authentication")
        try:
            with pymysql.connect(host="127.0.0.1", port=port, user="crm_test", password=test_pass,
                                 database="sales_copilot_test", connect_timeout=1) as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT VERSION()")
                    assert cursor.fetchone() == ("8.0.37",)
            break
        except pymysql.MySQLError:
            time.sleep(.5)
    else:
        raise SystemExit("Timed out connecting to isolated mysqld")
    init.unlink(missing_ok=True)
    print("Isolated MySQL authenticated (8.0.37)", flush=True)
    subprocess.run([sys.executable, "-m", "app.cli", "check-db", "--target", "test"],
                   env=env, cwd=backend, check=True)
    result = subprocess.run([sys.executable, *command], env=env, cwd=backend, check=False)
finally:
    init.unlink(missing_ok=True)
    if process.poll() is None:
        try:
            with pymysql.connect(host="127.0.0.1", port=port, user="root", password=root_pass,
                                 connect_timeout=1, read_timeout=2) as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SHUTDOWN")
        except pymysql.MySQLError:
            pass
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=10)
    scratch.cleanup()


raise SystemExit(result.returncode)
