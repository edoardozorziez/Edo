#!/usr/bin/env python3
"""Esito automatico delle schede della watchlist (SPEC v5).

  python watchlist_auto.py --diario <cartella del repository privato>

Legge watchlist.json e config.json (senza modificarli) e scrive automatico.json.
"""
import sys

from screener.watchlist_auto import main

if __name__ == "__main__":
    sys.exit(main())
