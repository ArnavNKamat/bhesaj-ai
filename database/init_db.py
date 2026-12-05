"""Create the BHESAJ database tables.

Usage (from the project root):
    python -m database.init_db            # create tables if they are missing
    python -m database.init_db --reset    # delete the database file first (DESTROYS DATA)
"""

import argparse
from pathlib import Path

from config import Config
from database.db import connect, create_tables


def init_database(db_path, reset=False):
    """Create the schema in db_path. With reset=True the old file is deleted first."""
    path = Path(db_path)
    if reset and path.exists():
        path.unlink()
    connection = connect(path)
    try:
        create_tables(connection)
    finally:
        connection.close()
    return path


def main():
    parser = argparse.ArgumentParser(description="Initialise the BHESAJ SQLite database.")
    parser.add_argument("--reset", action="store_true",
                        help="delete the existing database file before creating tables")
    args = parser.parse_args()
    path = init_database(Config.DATABASE, reset=args.reset)
    print(f"Database ready: {path}")


if __name__ == "__main__":
    main()
