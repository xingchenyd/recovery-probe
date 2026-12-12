"""Open a local session on Windows, macOS or Linux. No new process on repeat clicks."""
import json
import webbrowser
from urllib.request import urlopen
from urllib.error import URLError
from recovery_probe.web import make_server, PORT, NAME


def main():
    address = f"http://127.0.0.1:{PORT}/"
    try:
        with urlopen(address + "api/results", timeout=2) as response:
            state = json.load(response)
    except URLError:
        state = None
    if state is not None:
        if not state.get("scenarios") or state["scenarios"][0]["id"] != "before":
            raise SystemExit(f"{PORT} is in use")
        print("Already running", address)
        webbrowser.open(address)
        return
    print(f"Starting {NAME} ...", flush=True)
    with make_server(PORT) as server:
        print(address, "  Ctrl+C to stop this server", flush=True)
        webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
