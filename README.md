# AfriSolve
This is WebApp that seeks to connect developers to people and researchers who got software related problems to be solved. 

## Local setup

### Prerequisites
- Python 3.13 and [Pipenv](https://pipenv.pypa.io/)
- PostgreSQL running locally (or a connection string to one)
- Redis (optional for basic browsing, **required** for: cross-worker chat fan-out,
  and the Celery background tasks — GitHub milestone-sync and team-invite expiry)

### 1. Install dependencies
```
pipenv install
```

### 2. Configure environment variables
```
cp .env.example .env
```
Then fill in `.env`. Everything the app needs is read from there via
`django-environ` — nothing is hardcoded in `settings.py`. Notably:

- **Database**: `DB_NAME` / `DB_USER` / `DB_PASSWORD` / `DB_HOST` / `DB_PORT`
- **Cloudinary** (file storage): `CLOUDINARY_CLOUD_NAME` / `CLOUDINARY_API_KEY` /
  `CLOUDINARY_API_SECRET` / `CLOUDINARY_URL`
- **AbstractAPI** (email deliverability check at registration): `ABSTRACT_EMAIL_API_KEY`
- **Paystack** (escrow payments, test mode): `PAYSTACK_TEST_SECRET_KEY` /
  `PAYSTACK_TEST_PUBLIC_KEY`
- **GitHub** (admin-account milestone repo sync): `GITHUB_ADMIN_ACCOUNT` /
  `GITHUB_ADMIN_TOKEN` — see below for how to generate the token.
- **Redis**: `REDIS_URL` — leave blank to skip Redis entirely for local dev
  (chat falls back to an in-process layer, but Celery tasks won't run).

### 3. Generate a GitHub Personal Access Token
The account named in `GITHUB_ADMIN_ACCOUNT` is where confirmed-milestone repos get
forked into. To generate its token:
1. Log into that GitHub account.
2. Go to **Settings → Developer settings → Personal access tokens → Tokens (classic)**.
3. **Generate new token (classic)**.
4. Select the **`public_repo`** scope (use the broader `repo` scope instead if you
   need to fork private repositories too).
5. Copy the generated token into `GITHUB_ADMIN_TOKEN` in `.env`. It is never
   committed — `.env` is git-ignored.

### 4. Run migrations
```
pipenv run python manage.py migrate
```

### 5. Run the app
```
pipenv run python manage.py runserver
```
Daphne serves both HTTP and WebSocket traffic (real-time chat) through this command.

### 6. (Optional) Run Celery for background tasks
Needed for the GitHub milestone-sync task and the team-invite-expiry sweep. Requires
`REDIS_URL` to be set in `.env`.
```
pipenv run celery -A AfriSolve worker -l info
pipenv run celery -A AfriSolve beat -l info
```

### 7. Run tests
1. Run all test - pipenv run python manage.py test
2. Individual test run - eg., pipenv run python manage.py test problems.tests_security