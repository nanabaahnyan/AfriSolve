"""Item 3: forks a developer's confirmed-milestone repo into the platform's
admin-controlled GitHub account. Forking (not mirroring) is used because it's
a single REST call, preserves commit history/attribution, and needs no local
git/disk operations on the server."""

import re

import requests
from django.conf import settings

_REPO_PATH_RE = re.compile(r'^https://github\.com/(?P<owner>[\w.\-]+)/(?P<repo>[\w.\-]+)/?$')


class GitHubSyncError(Exception):
    pass


def parse_owner_repo(github_repo_url):
    match = _REPO_PATH_RE.match(github_repo_url or '')
    if not match:
        raise GitHubSyncError(f"'{github_repo_url}' is not a valid GitHub repository URL.")
    return match.group('owner'), match.group('repo')


def fork_repo_for_admin(github_repo_url, timeout=15):
    """Forks {owner}/{repo} into settings.GITHUB_ADMIN_ACCOUNT.

    Returns the fork's html_url on success. Raises GitHubSyncError on any
    failure (invalid/private repo without access, rate limiting, network
    errors) with a message safe to store/display to an admin.
    """
    token = settings.GITHUB_ADMIN_TOKEN
    if not token:
        raise GitHubSyncError("GITHUB_ADMIN_TOKEN is not configured — see .env.example.")

    owner, repo = parse_owner_repo(github_repo_url)

    try:
        response = requests.post(
            f"https://api.github.com/repos/{owner}/{repo}/forks",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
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
    if not fork_url:
        raise GitHubSyncError("GitHub did not return a fork URL in its response.")
    return fork_url
