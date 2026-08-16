"""Item 3: forks a developer's submitted-milestone repo into the platform's
admin-controlled GitHub account, and re-syncs that fork with the developer's
latest commits on every subsequent submission. Forking (not mirroring) is
used because it's a single REST call, preserves commit history/attribution,
and needs no local git/disk operations on the server."""

import re

import requests
from django.conf import settings

_REPO_PATH_RE = re.compile(r'^https://github\.com/(?P<owner>[\w.\-]+)/(?P<repo>[\w.\-]+)/?$')

_GITHUB_HEADERS_BASE = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


class GitHubSyncError(Exception):
    pass


def parse_owner_repo(github_repo_url):
    match = _REPO_PATH_RE.match(github_repo_url or '')
    if not match:
        raise GitHubSyncError(f"'{github_repo_url}' is not a valid GitHub repository URL.")
    return match.group('owner'), match.group('repo')


def fork_repo_for_admin(github_repo_url, timeout=15):
    """Forks {owner}/{repo} into settings.GITHUB_ADMIN_ACCOUNT if not already
    forked, then pulls the developer's latest commits into that fork via
    GitHub's merge-upstream API — so every submission re-syncs the admin's
    copy with what the developer just pushed, not just a one-time snapshot
    from the very first fork.

    Returns the fork's html_url on success. Raises GitHubSyncError only for
    failures that mean no admin-side copy exists at all (invalid/private
    repo without access, rate limiting, network errors, missing token) —
    a merge-upstream conflict on an already-existing fork is logged but does
    not fail the sync, since the fork itself still has a working copy of
    the code.
    """
    token = settings.GITHUB_ADMIN_TOKEN
    if not token:
        raise GitHubSyncError("GITHUB_ADMIN_TOKEN is not configured — see .env.example.")

    owner, repo = parse_owner_repo(github_repo_url)
    headers = {**_GITHUB_HEADERS_BASE, "Authorization": f"Bearer {token}"}

    try:
        response = requests.post(
            f"https://api.github.com/repos/{owner}/{repo}/forks",
            headers=headers,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise GitHubSyncError(f"Network error contacting GitHub: {exc}") from exc

    if response.status_code == 403 and 'rate limit' in response.text.lower():
        raise GitHubSyncError("GitHub API rate limit exceeded — try again later.")
    if response.status_code == 404:
        raise GitHubSyncError(f"Repository {owner}/{repo} not found or not accessible with the configured token.")
    if response.status_code not in (200, 202):
        raise GitHubSyncError(f"GitHub fork request failed ({response.status_code}): {response.text[:300]}")

    data = response.json()
    fork_url = data.get('html_url')
    fork_full_name = data.get('full_name')
    default_branch = data.get('default_branch') or 'main'
    if not fork_url or not fork_full_name:
        raise GitHubSyncError("GitHub did not return a fork URL in its response.")

    # Pull the developer's latest commits into the fork's default branch.
    # Idempotent/safe to call every time a milestone is submitted — GitHub
    # reports back "already up to date" when there's nothing new to pull,
    # and a merge conflict here doesn't invalidate the fork that already
    # exists, so it's logged rather than raised.
    try:
        sync_response = requests.post(
            f"https://api.github.com/repos/{fork_full_name}/merge-upstream",
            headers=headers,
            json={"branch": default_branch},
            timeout=timeout,
        )
        if sync_response.status_code == 409:
            import logging
            logging.getLogger(__name__).warning(
                "GitHub merge-upstream conflict syncing %s — fork exists but "
                "couldn't fast-forward to the latest upstream commit.", fork_full_name,
            )
    except requests.RequestException as exc:
        import logging
        logging.getLogger(__name__).warning(
            "GitHub merge-upstream request failed for %s: %s", fork_full_name, exc,
        )

    return fork_url
