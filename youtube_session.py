#!/usr/bin/env python3

import os
import json
import webbrowser
from datetime import datetime

SESSION_FILE = "session_status.txt"

def banner():
    print("\033[96m")
    print("╔══════════════════════════════════╗")
    print("║       NEXA YOUTUBE SESSION       ║")
    print("║          SESSION MANAGER         ║")
    print("╚══════════════════════════════════╝")
    print("\033[0m")

def save_status(status):
    data = {
        "service": "YouTube",
        "status": status,
        "updated_at": datetime.now().isoformat()
    }

    with open(SESSION_FILE, "w") as file:
        json.dump(data, file, indent=4)

def main():
    banner()

    print("[1] Request permission")
    print("[2] Open YouTube")
    print("[3] Check session confirmation")
    print("[4] Exit")

    choice = input("\nSelect option: ").strip()

    if choice == "1":
        permission = input(
            "\nAllow this script to open YouTube? (yes/no): "
        ).lower()

        if permission == "yes":
            print("\n[+] Permission granted.")
            webbrowser.open("https://www.youtube.com/")
        else:
            print("\n[-] Permission denied.")

    elif choice == "2":
        webbrowser.open("https://www.youtube.com/")
        print("[+] YouTube opened.")

    elif choice == "3":
        answer = input(
            "\nAre you signed in to your YouTube account? (yes/no): "
        ).lower()

        if answer == "yes":
            save_status("User confirmed signed in")
            print("[+] Session confirmation saved.")
        else:
            save_status("User confirmed not signed in")
            print("[-] No signed-in session confirmed.")

    elif choice == "4":
        print("Exiting Nexa Session Manager.")

    else:
        print("Invalid option.")

if __name__ == "__main__":
    main()
