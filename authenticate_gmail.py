"""
authenticate_gmail.py — Interactive Gmail Re-Authentication for Veronica AI

Deletes any old/expired token.json and launches a local browser window to sign in
to your Google Account and generate a fresh token.json.
"""

import os
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

PROJECT_DIR = Path(__file__).resolve().parent
CREDENTIALS_PATH = PROJECT_DIR / "credentials.json"
TOKEN_PATH = PROJECT_DIR / "token.json"

SCOPES = [
    'https://www.googleapis.com/auth/gmail.modify',
    'https://www.googleapis.com/auth/gmail.send'
]

def authenticate_gmail():
    if not CREDENTIALS_PATH.exists():
        print(f"Error: {CREDENTIALS_PATH} not found!")
        print("Please place your credentials.json file in D:\\Chanda_Ai\\")
        return

    # Delete expired/invalid token if it exists
    if TOKEN_PATH.exists():
        print("Removing old/expired token.json...")
        TOKEN_PATH.unlink()

    print("\nInitiating Gmail OAuth Authentication...")
    print("A browser window will open shortly. Please select your Google account and grant permissions.\n")

    flow = InstalledAppFlow.from_client_secrets_file(
        str(CREDENTIALS_PATH),
        scopes=SCOPES
    )
    
    # Runs local server on port 0 (finds an open local port) to complete OAuth flow
    creds = flow.run_local_server(port=0)

    # Save fresh token.json
    TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    print(f"\nSUCCESS! Fresh Gmail token saved to: {TOKEN_PATH}")
    print("Veronica can now access your Gmail again!")

if __name__ == "__main__":
    authenticate_gmail()
