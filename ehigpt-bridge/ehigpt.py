"""ehigpt-bridge: login | logout | models | serve. See README.md."""

import argparse
import os
import sys

import auth
import bridge


def main(argv=None):
    p = argparse.ArgumentParser(prog="ehigpt")
    sub = p.add_subparsers(dest="cmd", required=True)
    lg = sub.add_parser("login", help="sign in with ChatGPT in the browser (loopback, PKCE)")
    lg.add_argument("--port", type=int, default=1455)
    sub.add_parser("logout", help="revoke the session and clear local tokens (account and host ID kept)")
    sub.add_parser("models", help="list the models this ChatGPT account may use")
    sv = sub.add_parser("serve", help="serve /v1/chat/completions for TECHO5")
    sv.add_argument("--model", required=True, help="a slug from `models`")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8088)
    a = p.parse_args(argv)
    cfg = auth.config_dir()
    try:
        if a.cmd == "login":
            c = auth.login(cfg, port=a.port)
            print(f"Accesso riuscito come {c['email'] or c['subject']}. Credenziali in {cfg}.")
        elif a.cmd == "logout":
            if auth.logout(cfg):
                print("Disconnesso: nessun token locale rimasto; revoca confermata o niente da revocare.")
            else:
                print("Token locali cancellati, ma la revoca remota NON è confermata: "
                      "scollega l'app da ChatGPT → Impostazioni.", file=sys.stderr)
        elif a.cmd == "models":
            for slug, name in bridge.list_models(cfg):
                print(f"{slug}\t{name}")
        else:
            # The secret comes from the environment, never argv, which other users can read in `ps`.
            srv = bridge.make_server(a.host, a.port, a.model, cfg, os.environ.get("EHIGPT_BRIDGE_SECRET", ""))
            bridge.start_warm_spare()
            print(f"In ascolto su http://{a.host}:{a.port}/v1/chat/completions (modello {a.model})")
            srv.serve_forever()
    except (auth.LoginError, auth.AuthError, ValueError, OSError) as e:  # OSError: e.g. port in use
        sys.exit(f"errore: {e}")
    except bridge.BridgeError as e:
        sys.exit(f"errore: {e.message}")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
