# LuxClean Documentation

A short technical reference for LuxClean. For installation steps, see the [README](README.md).

**Live site:** [https://luxclean.antonvelev.dev/](https://luxclean.antonvelev.dev/)

## Overview

Customers pick a service variant, fill in the order form with a live price calculator, choose a free time slot and receive a confirmation email. The owner manages orders and services from a custom admin panel. Customers do not need an account.

Slow and recurring work is kept out of the request cycle: confirmation emails are sent in the background by a Celery worker, and order statuses are kept correct by a Celery Beat schedule.

## Architecture

A standard Django project split into small apps, with class-based views and server-rendered templates. HTMX and some vanilla JavaScript handle the interactive parts. Background work runs on Celery, with Redis as the message broker.

| App | Purpose |
|-----|---------|
| `web` | Home, about and contacts pages |
| `services` | Services and their variants |
| `orders` | Order form, calendar and confirmation |
| `users` | Custom user model (`users.User`), used for admin accounts |
| `core` | Choices, validators, confirmation email, Celery tasks, admin dashboard, management command |

Templates are in `templates/`, CSS and JavaScript in `static/`, uploaded images in `media/`.

### Asynchronous architecture

Three kinds of work leave the web request and run in their own containers:

| Service | Role |
|---------|------|
| **Redis** | Message broker. Holds the task queues between Django, the worker and Beat |
| **Celery worker** | Consumes tasks from Redis and executes them, for example sending the confirmation email |
| **Celery Beat** | The scheduler. Puts the status-update task on the queue every 30 minutes during working hours |
| **Redis Insight** | Web UI for looking at Redis: queues, keys and the messages waiting to be processed |

```mermaid
flowchart LR
    Browser --> Nginx --> Gunicorn --> Django
    Django --> PostgreSQL[(PostgreSQL)]
    Django -- "queue email task" --> Redis[(Redis)]
    Beat[Celery Beat] -- "every 30 min, work hours" --> Redis
    Redis --> Worker[Celery worker]
    Worker -- "send email" --> Brevo[Brevo API]
    Worker -- "change_orders_status" --> PostgreSQL
    Insight[Redis Insight] -. "monitoring" .-> Redis
```

## Database

PostgreSQL. The ERD below includes the tables Django creates for auth, sessions and the admin log.

![ERD](docs/erd.png)

The LuxClean tables:

```mermaid
erDiagram
    SERVICE ||--o{ SERVICE_VARIANT : has
    SERVICE_VARIANT ||--o{ ORDER_ITEM : "ordered as"
    ORDER ||--|{ ORDER_ITEM : contains

    SERVICE {
        bigint id PK
        varchar name
        text description
        varchar image
        varchar slug UK
    }
    SERVICE_VARIANT {
        bigint id PK
        bigint service_id FK
        varchar name UK
        decimal price
        int execution_time_in_minutes
        varchar image
    }
    ORDER {
        bigint id PK
        varchar full_name
        varchar phone_number
        varchar email
        varchar city
        text address
        timestamptz requested_date
        timestamptz end_hour
        decimal total_price
        varchar status
        timestamptz created_at
        timestamptz updated_at
    }
    ORDER_ITEM {
        bigint id PK
        bigint order_id FK
        bigint service_id FK
        int quantity
    }
```

- **Service:** the slug is generated from the Bulgarian name when empty. The image must be at least 1920x800 px.
- **ServiceVariant:** the priced option that customers actually order. It stores the price and how long the work takes.
- **Order:** statuses are `new`, `in_process`, `finished` and `denied`. `end_hour` is the start plus the total execution time.
- **OrderItem:** a variant and a quantity. The variant relation is `PROTECT`, so a variant that has been ordered cannot be deleted.

## Pages

| URL | Description |
|-----|-------------|
| `/` | Home page |
| `/about/`, `/contacts/` | Static pages |
| `/services/list/` | All services |
| `/services/<slug>/` | Service with its variants |
| `/orders/create/` | Calculator and order form |
| `/orders/calendar/` | Free and taken slots for a date (HTMX) |
| `/orders/confirmation/` | Shown once after a successful order |
| `/admin/` | Admin panel |

## Ordering rules

- Price and duration are always recalculated on the server from database prices.
- Orders of 200 EUR or more get a 5% discount.
- Bookings start between 09:00 and 17:30, on the hour or half hour, and must end by 18:30 the same day.
- The order and its items are saved in one transaction. After the commit, the confirmation email is queued as a Celery task, so the customer gets the confirmation page immediately and the email is sent by the worker.

## Admin panel

Built with django-unfold. Orders have status badges, filters, search, inline items and bulk status actions, and the sidebar shows how many orders are still new. The dashboard shows revenue, order counts, a 14-day trend, orders by status and the top services. Its data comes from `core/admin_dashboard.py`.

## Background tasks

Background work uses **Celery** with **Redis** as the broker. The worker and the scheduler run in their own containers, next to the web application.

### Confirmation email

When an order is saved, the confirmation email is not sent inside the request. A task is put on the Redis queue and the Celery worker picks it up and sends the email through Brevo. An email provider problem therefore no longer affects the customer's order or the page they see.

### Scheduled order status updates

**Celery Beat** runs the status update on a schedule, every 30 minutes during working hours. The task runs the same logic as the management command:

```bash
python manage.py change_orders_status
```

It updates `new` and `in_process` orders by the current time (`in_process` once started, `finished` once ended). Because Beat runs it automatically, no cron job is needed, and order statuses stay correct throughout the working day. The command can still be run by hand at any time.

### Monitoring with Redis Insight

Redis Insight is a web interface for the Redis container. It is used to look at the queues, check how many tasks are waiting and inspect the stored keys while debugging. It is a tool for the developer and should not be exposed to the public internet.

## Email

The confirmation email (plain text and HTML, in Bulgarian) is sent by the Celery worker through django-anymail and the Brevo API. For local work, use Django's console email backend.

## Configuration

Settings come from environment variables in `.env`: `SECRET_KEY`, `DEBUG`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `DB_HOST`, `DB_PORT`, `EMAIL_BACKEND`, `BREVO_API_KEY`, `BREVO_API_URL` and `CELERY_BROKER_URL` (the Redis address, for example `redis://redis:6379/0`). The time zone is `Europe/Sofia`, and Celery Beat uses it for the working-hours schedule.

## Deployment

The live site runs on an AWS EC2 instance, with every part of the stack in its own Docker container:

| Component | Role |
|-----------|------|
| **AWS EC2** | The server that hosts the containers |
| **Nginx** | Reverse proxy: receives incoming HTTP requests and forwards them to Gunicorn |
| **Gunicorn** | Production WSGI server that runs the Django application |
| **PostgreSQL** | The database, in its own container |
| **Redis** | Message broker for Celery |
| **Celery worker** | Runs background tasks, such as sending emails |
| **Celery Beat** | Schedules the periodic order status update |
| **Redis Insight** | Web UI for monitoring Redis and the queues |

Request flow:

```
Browser  →  Nginx (reverse proxy)  →  Gunicorn (WSGI)  →  Django  →  PostgreSQL
```

Background flow:

```
Django  →  Redis (queue)  →  Celery worker  →  Brevo API (email)
Celery Beat  →  Redis (queue)  →  Celery worker  →  PostgreSQL (order statuses)
```

In production, set `DEBUG` to anything other than `True` and fill in the real database, Brevo and Redis credentials in `.env` on the server. Run only one Celery Beat container, otherwise scheduled tasks would be queued more than once.

## Docker and CI

- `docker-compose.yml` runs the app, PostgreSQL 18, Redis, the Celery worker, Celery Beat and Redis Insight, with the Django development server, for local development and testing. The live site runs behind Gunicorn and Nginx instead (see [Deployment](#deployment)).
- GitHub Actions (`.github/workflows/ci.yml`) runs on pushes and pull requests to `main`. It builds the image, runs the migrations and runs the tests.

## Testing

```bash
python manage.py test
```

33 tests for the `orders` and `services` apps: forms, models and views, including price and discount calculation, booking validation and the confirmation email.

## Known limitations

- The overlap check only tests the start of a new order, not its full duration, and it counts denied orders as taken. There is also no locking, so two simultaneous requests for the same slot could both pass.
- The confirmation email is sent in the background, so a failure of the email provider no longer breaks the request, but the customer is not told if the email could not be delivered. Failed tasks have to be checked in the worker logs.
- Order statuses are updated every 30 minutes, so a status can be up to 30 minutes behind the real time.
- Celery Beat is a single scheduler. If its container is down, scheduled status updates pause until it is started again.
- `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` and `DEFAULT_FROM_EMAIL` are hardcoded in the settings instead of being read from environment variables.
- Only Sofia is available as a city, and orders are not linked to user accounts.# LuxClean Documentation
 
A short technical reference for LuxClean. For installation steps, see the [README](README.md).
 
**Live site:** [https://YOUR-DOMAIN](https://YOUR-DOMAIN)
 
## Overview
 
Customers pick a service variant, fill in the order form with a live price calculator, choose a free time slot and receive a confirmation email. The owner manages orders and services from a custom admin panel. Customers do not need an account.
 
## Architecture
 
A standard Django project split into small apps, with class-based views and server-rendered templates. HTMX and some vanilla JavaScript handle the interactive parts.
 
| App | Purpose |
|-----|---------|
| `web` | Home, about and contacts pages |
| `services` | Services and their variants |
| `orders` | Order form, calendar and confirmation |
| `users` | Custom user model (`users.User`), used for admin accounts |
| `core` | Choices, validators, confirmation email, admin dashboard, management command |
 
Templates are in `templates/`, CSS and JavaScript in `static/`, uploaded images in `media/`.
 
## Database
 
PostgreSQL. The ERD below includes the tables Django creates for auth, sessions and the admin log.
 
![ERD](docs/erd.png)
 
The LuxClean tables:
 
```mermaid
erDiagram
    SERVICE ||--o{ SERVICE_VARIANT : has
    SERVICE_VARIANT ||--o{ ORDER_ITEM : "ordered as"
    ORDER ||--|{ ORDER_ITEM : contains
 
    SERVICE {
        bigint id PK
        varchar name
        text description
        varchar image
        varchar slug UK
    }
    SERVICE_VARIANT {
        bigint id PK
        bigint service_id FK
        varchar name UK
        decimal price
        int execution_time_in_minutes
        varchar image
    }
    ORDER {
        bigint id PK
        varchar full_name
        varchar phone_number
        varchar email
        varchar city
        text address
        timestamptz requested_date
        timestamptz end_hour
        decimal total_price
        varchar status
        timestamptz created_at
        timestamptz updated_at
    }
    ORDER_ITEM {
        bigint id PK
        bigint order_id FK
        bigint service_id FK
        int quantity
    }
```
 
- **Service:** the slug is generated from the Bulgarian name when empty. The image must be at least 1920x800 px.
- **ServiceVariant:** the priced option that customers actually order. It stores the price and how long the work takes.
- **Order:** statuses are `new`, `in_process`, `finished` and `denied`. `end_hour` is the start plus the total execution time.
- **OrderItem:** a variant and a quantity. The variant relation is `PROTECT`, so a variant that has been ordered cannot be deleted.
## Pages
 
| URL | Description |
|-----|-------------|
| `/` | Home page |
| `/about/`, `/contacts/` | Static pages |
| `/services/list/` | All services |
| `/services/<slug>/` | Service with its variants |
| `/orders/create/` | Calculator and order form |
| `/orders/calendar/` | Free and taken slots for a date (HTMX) |
| `/orders/confirmation/` | Shown once after a successful order |
| `/admin/` | Admin panel |
 
## Ordering rules
 
- Price and duration are always recalculated on the server from database prices.
- Orders of 200 EUR or more get a 5% discount.
- Bookings start between 09:00 and 17:30, on the hour or half hour, and must end by 18:30 the same day.
- The order and its items are saved in one transaction, and the confirmation email is sent after the commit.
## Admin panel
 
Built with django-unfold. Orders have status badges, filters, search, inline items and bulk status actions, and the sidebar shows how many orders are still new. The dashboard shows revenue, order counts, a 14-day trend, orders by status and the top services. Its data comes from `core/admin_dashboard.py`.
 
## Management command
 
```bash
python manage.py change_orders_status
```
 
Updates `new` and `in_process` orders by the current time (`in_process` once started, `finished` once ended). It is not scheduled by the project, so run it with cron or similar.
 
## Email
 
The confirmation email (plain text and HTML, in Bulgarian) is sent through django-anymail and the Brevo API. For local work, use Django's console email backend.
 
## Configuration
 
Settings come from environment variables in `.env`: `SECRET_KEY`, `DEBUG`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `DB_HOST`, `DB_PORT`, `EMAIL_BACKEND`, `BREVO_API_KEY` and `BREVO_API_URL`. The time zone is `Europe/Sofia`.
 
## Deployment
 
The live site runs on an AWS EC2 instance, with every part of the stack in Docker containers:
 
| Component | Role |
|-----------|------|
| **AWS EC2** | The server that hosts the containers |
| **Nginx** | Reverse proxy: receives incoming HTTP requests and forwards them to Gunicorn |
| **Gunicorn** | Production WSGI server that runs the Django application |
| **PostgreSQL** | The database, in its own container |
 
Request flow:
 
```
Browser  →  Nginx (reverse proxy)  →  Gunicorn (WSGI)  →  Django  →  PostgreSQL
```
 
In production, set `DEBUG` to anything other than `True` and fill in the real database and Brevo credentials in `.env` on the server.
 
## Docker and CI
 
- `docker-compose.yml` runs the app and PostgreSQL 18 with the Django development server, for local development and testing. The live site runs behind Gunicorn and Nginx instead (see [Deployment](#deployment)).
- GitHub Actions (`.github/workflows/ci.yml`) runs on pushes and pull requests to `main`. It builds the image, runs the migrations and runs the tests.
## Testing
 
```bash
python manage.py test
```
 
28 tests for the `orders` and `services` apps: forms, models and views, including price and discount calculation, booking validation and the confirmation email.
 
## Known limitations
 
- The overlap check only tests the start of a new order, not its full duration, and it counts denied orders as taken. There is also no locking, so two simultaneous requests for the same slot could both pass.
- The confirmation email is sent during the request. A provider outage after the order is saved would show an error page.
- `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` and `DEFAULT_FROM_EMAIL` are hardcoded in the settings instead of being read from environment variables.
- Only Sofia is available as a city, and orders are not linked to user accounts.
