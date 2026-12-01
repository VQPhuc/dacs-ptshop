import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend')))
from app import app, db
from sqlalchemy import text

with app.app_context():
    try:
        # Add GoogleID column
        db.session.execute(text("ALTER TABLE dbo.Users ADD GoogleID VARCHAR(255) NULL"))
        print("Added GoogleID column.")
    except Exception as e:
        print(f"Error adding GoogleID (maybe it exists?): {e}")

    try:
        # Add FacebookID column
        db.session.execute(text("ALTER TABLE dbo.Users ADD FacebookID VARCHAR(255) NULL"))
        print("Added FacebookID column.")
    except Exception as e:
        print(f"Error adding FacebookID (maybe it exists?): {e}")

    try:
        # Make Password column nullable
        db.session.execute(text("ALTER TABLE dbo.Users ALTER COLUMN Password VARCHAR(255) NULL"))
        print("Made Password column nullable.")
    except Exception as e:
        print(f"Error altering Password column: {e}")

    db.session.commit()
    print("Database update finished.")
