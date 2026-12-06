"""Demo data. `python -m app.seed` creates the employees and indexes the sample documents."""
from . import config, db, rag
from .auth import hash_password

DEMO_PASSWORD = "demo1234"

# id, name, email, department, role, manager_id, is_admin, joined_on
EMPLOYEES = [
    (1, "Anita Rao", "anita.rao@meridianworks.example", "HR", "HR Head", None, 1, "2019-04-01"),
    (2, "Rahul Mehta", "rahul.mehta@meridianworks.example", "Operations", "Operations Manager", 1, 0, "2020-08-17"),
    (3, "Priya Sharma", "priya.sharma@meridianworks.example", "Operations", "Operations Executive", 2, 0, "2023-02-06"),
    (4, "Arjun Nair", "arjun.nair@meridianworks.example", "IT", "IT Lead", 1, 0, "2021-01-11"),
    (5, "Sneha Iyer", "sneha.iyer@meridianworks.example", "IT", "IT Support Engineer", 4, 0, "2024-06-03"),
    (6, "Karan Patel", "karan.patel@meridianworks.example", "HR", "HR Executive", 1, 0, "2025-09-15"),
]
ENTITLED = {"casual": 12, "sick": 10, "earned": 18}
# employee id -> days already used this year
USED = {
    1: {"casual": 5, "sick": 1, "earned": 8},
    2: {"casual": 7, "sick": 3, "earned": 10},
    3: {"casual": 3, "sick": 4, "earned": 6},
    4: {"casual": 10, "sick": 0, "earned": 12},
    5: {"casual": 11, "sick": 2, "earned": 3},
    6: {"casual": 1, "sick": 0, "earned": 0},
}


def seed_employees() -> None:
    db.init_db()
    with db.connect() as conn:
        if conn.execute("SELECT COUNT(*) AS n FROM employees").fetchone()["n"]:
            return
        password_hash = hash_password(DEMO_PASSWORD)
        for emp in EMPLOYEES:
            conn.execute(
                "INSERT INTO employees (id, name, email, department, role, manager_id, is_admin, joined_on, password_hash) "
                "VALUES (?,?,?,?,?,?,?,?,?)", (*emp, password_hash))
            for leave_type, entitled in ENTITLED.items():
                conn.execute("INSERT INTO leave_balances VALUES (?,?,?,?)",
                             (emp[0], leave_type, entitled, USED[emp[0]][leave_type]))


def seed_documents() -> list[dict]:
    with db.connect() as conn:
        database_is_empty = not conn.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"]
    if database_is_empty:
        rag.reset_index()  # the database was reset, so drop chunks left over from before
    docs = []
    for path in sorted(config.SAMPLE_DOCS_DIR.iterdir()):
        if path.suffix.lower() in config.ALLOWED_EXTENSIONS:
            docs.append(rag.ingest(path.name, path.read_bytes(), uploaded_by=1))
    return docs


if __name__ == "__main__":
    seed_employees()
    print("Employees ready. Indexing sample documents (the first run downloads the embedding model, about 80 MB)...")
    for doc in seed_documents():
        print(f"  {doc['filename']}: {doc['chunk_count']} chunks, version {doc['version']}")
    print(f"Done. Sign in with any seeded email and the password '{DEMO_PASSWORD}'.")
