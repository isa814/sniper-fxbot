"""MetaTrader 5 connection helpers.

Two safe connection modes are supported:
1. Use the currently opened and logged-in MT5 terminal.
2. Use MT5_LOGIN, MT5_PASSWORD, MT5_SERVER, and optional MT5_PATH from .env.

This module does not send, modify, or close trades.
"""

from typing import Optional

import MetaTrader5 as mt5

from config.settings import MT5_LOGIN, MT5_PASSWORD, MT5_PATH, MT5_SERVER


def _has_login_credentials() -> bool:
    """Return True only when the required credential variables are present."""
    return bool(MT5_LOGIN and MT5_PASSWORD and MT5_SERVER)


def _initialize_terminal() -> bool:
    """Initialize MT5 with an optional terminal path."""
    if MT5_PATH:
        print("Initializing MT5 using MT5_PATH from environment variables.")
        return mt5.initialize(path=MT5_PATH)

    print("Initializing currently opened MetaTrader 5 terminal.")
    return mt5.initialize()


def _login_with_environment_credentials() -> bool:
    """Log in with .env credentials after MT5 has initialized."""
    try:
        login = int(MT5_LOGIN)
    except ValueError:
        print("MT5_LOGIN must be a number. Check your .env file.")
        return False

    print("MT5 credentials found. Attempting demo account login from environment variables.")
    authorized = mt5.login(login=login, password=MT5_PASSWORD, server=MT5_SERVER)
    if authorized:
        print("MT5 login successful.")
        return True

    print(f"MT5 login failed: {mt5.last_error()}")
    print("Check MT5_LOGIN, MT5_PASSWORD, MT5_SERVER, and your demo account status.")
    return False


def connect_to_mt5() -> bool:
    """Initialize MT5 and authorize the account when credentials are provided."""
    try:
        if not _initialize_terminal():
            print(f"MT5 initialization failed: {mt5.last_error()}")
            print("Mode 1: open MT5 manually, log into a demo account, then rerun.")
            print("Mode 2: set MT5_LOGIN, MT5_PASSWORD, MT5_SERVER, and optionally MT5_PATH in .env.")
            return False

        if _has_login_credentials():
            if not _login_with_environment_credentials():
                return False
        else:
            print("No complete MT5 credentials found in .env.")
            print("Using the currently opened/logged-in MT5 terminal session.")

        account_info = mt5.account_info()
        if account_info is None:
            print(f"MT5 is initialized, but no account is authorized: {mt5.last_error()}")
            print("Log into a demo account in MT5 or add demo credentials to .env.")
            return False

        print("Connected and authorized with MetaTrader 5.")
        return True
    except Exception as error:
        print(f"Error while connecting to MT5: {error}")
        return False


def print_account_info() -> Optional[object]:
    """Print basic account information from MT5."""
    try:
        account_info = mt5.account_info()
        if account_info is None:
            print(f"Could not read account info: {mt5.last_error()}")
            return None

        print("Account information:")
        print(f"Login: {account_info.login}")
        print(f"Balance: {account_info.balance}")
        print(f"Equity: {account_info.equity}")
        print(f"Server: {account_info.server}")
        print(f"Currency: {account_info.currency}")
        return account_info
    except Exception as error:
        print(f"Error while reading account info: {error}")
        return None


def disconnect_from_mt5() -> None:
    """Close the MetaTrader 5 terminal connection safely."""
    try:
        mt5.shutdown()
        print("\nDisconnected from MetaTrader 5.")
    except Exception as error:
        print(f"Error while disconnecting from MT5: {error}")
