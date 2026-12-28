"""Tell the owner something needs attention by opening a GitHub issue that tags him (GitHub emails him).
Runs started by the bot itself don't reliably email the owner when they fail, so this doesn't depend on that."""
import os
import subprocess
import sys


def alert(text):
    """True if the issue was opened. Never raises: a failed alert must not stop trading."""
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        print("alert (not on GitHub):", text)
        return False
    run = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
    try:
        subprocess.run(["gh", "api", "-X", "POST", f"repos/{repo}/issues", "-f", "title=Trading bots need attention",
                        "-f", f"body=@{repo.split('/')[0]} {text}\n\nLog: {run}"],
                       check=True, timeout=60, stdout=subprocess.DEVNULL)
        return True
    except Exception as e:
        print(f"could not send alert: {type(e).__name__}")
        return False


if __name__ == "__main__":
    raise SystemExit(0 if alert(" ".join(sys.argv[1:]) or "Test alert.") else 1)
