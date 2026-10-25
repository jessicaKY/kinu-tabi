"""Initial catalog, store inventory and reception slots; no seed import."""
from alembic import op

revision = "0001_catalog_inventory_slots"
down_revision = None
branch_labels = None
depends_on = None

# Immutable migration SQL; later schema changes belong in new revisions.
DDL = [
    """CREATE TABLE stores (
        id text PRIMARY KEY,
        name text NOT NULL,
        city text NOT NULL CHECK (city IN ('tokyo', 'kyoto')),
        postal_code text NOT NULL,
        address text NOT NULL,
        transport text NOT NULL,
        timezone text NOT NULL DEFAULT 'Asia/Tokyo' CHECK (timezone = 'Asia/Tokyo'),
        opening_time time NOT NULL,
        closing_time time NOT NULL,
        last_dressing_time time NOT NULL,
        return_deadline time NOT NULL,
        weekly_closed_days smallint[] NOT NULL DEFAULT '{}'
            CHECK (weekly_closed_days <@ ARRAY[0,1,2,3,4,5,6]::smallint[]),
        special_closures date[] NOT NULL DEFAULT '{}',
        hours text NOT NULL,
        image_url text,
        image_alt text,
        is_active boolean NOT NULL DEFAULT true,
        is_demo boolean NOT NULL DEFAULT true,
        source_url text,
        source_note text,
        CHECK (opening_time <= last_dressing_time AND last_dressing_time <= return_deadline
            AND return_deadline <= closing_time)
    )""",
    """CREATE TABLE kimonos (
        id text PRIMARY KEY,
        name text NOT NULL,
        gender text NOT NULL CHECK (gender IN ('FEMALE', 'MALE')),
        color text NOT NULL,
        image_url text,
        is_active boolean NOT NULL DEFAULT true
    )""",
    """CREATE TABLE belts (
        id text PRIMARY KEY,
        name text NOT NULL,
        color text NOT NULL,
        image_url text,
        price_jpy integer NOT NULL CHECK (price_jpy >= 0),
        is_active boolean NOT NULL DEFAULT true
    )""",
    """CREATE TABLE photography_options (
        id text PRIMARY KEY,
        name text NOT NULL,
        description text NOT NULL,
        price_jpy integer CHECK (price_jpy >= 0),
        duration_minutes integer CHECK (duration_minutes >= 0),
        photo_count integer CHECK (photo_count >= 0),
        booking_mode text NOT NULL CHECK (booking_mode IN ('ONLINE', 'ON_SITE_ONLY')),
        pricing_unit text CHECK (pricing_unit = 'PER_BOOKING'),
        max_participants smallint CHECK (max_participants BETWEEN 1 AND 3),
        is_active boolean NOT NULL DEFAULT true,
        CHECK (booking_mode <> 'ONLINE' OR (price_jpy IS NOT NULL AND duration_minutes IS NOT NULL
            AND photo_count IS NOT NULL AND pricing_unit IS NOT NULL AND max_participants IS NOT NULL))
    )""",
    """CREATE TABLE plans (
        id text PRIMARY KEY,
        name text NOT NULL,
        kind text NOT NULL CHECK (kind IN ('SINGLE', 'COUPLE')),
        description text NOT NULL,
        participant_count smallint NOT NULL CHECK (participant_count BETWEEN 1 AND 3),
        kimono_count smallint NOT NULL CHECK (kimono_count = participant_count),
        max_participants smallint NOT NULL CHECK (max_participants BETWEEN participant_count AND 3),
        price_jpy integer NOT NULL CHECK (price_jpy >= 0),
        currency text NOT NULL DEFAULT 'JPY' CHECK (currency = 'JPY'),
        tax_included boolean NOT NULL DEFAULT true CHECK (tax_included),
        pricing_unit text NOT NULL CHECK (pricing_unit = 'PER_PACKAGE'),
        additional_guest_price_jpy integer NOT NULL CHECK (additional_guest_price_jpy >= 0),
        included_services text[] NOT NULL DEFAULT '{}',
        image_url text,
        is_active boolean NOT NULL DEFAULT true,
        sort_order integer NOT NULL DEFAULT 0 CHECK (sort_order >= 0),
        is_demo boolean NOT NULL DEFAULT true,
        source_url text,
        source_note text,
        CHECK ((kind = 'SINGLE' AND participant_count = 1) OR (kind = 'COUPLE' AND participant_count = 2))
    )""",
    """CREATE TABLE plan_stores (
        plan_id text NOT NULL REFERENCES plans(id),
        store_id text NOT NULL REFERENCES stores(id),
        PRIMARY KEY (plan_id, store_id)
    )""",
    """CREATE TABLE photography_option_stores (
        photography_option_id text NOT NULL REFERENCES photography_options(id),
        store_id text NOT NULL REFERENCES stores(id),
        PRIMARY KEY (photography_option_id, store_id)
    )""",
    """CREATE TABLE plan_belts (
        plan_id text NOT NULL REFERENCES plans(id),
        belt_id text NOT NULL REFERENCES belts(id),
        is_included boolean NOT NULL DEFAULT false,
        PRIMARY KEY (plan_id, belt_id)
    )""",
    """CREATE TABLE plan_photography_options (
        plan_id text NOT NULL REFERENCES plans(id),
        photography_option_id text NOT NULL REFERENCES photography_options(id),
        is_included boolean NOT NULL DEFAULT false,
        PRIMARY KEY (plan_id, photography_option_id)
    )""",
    """CREATE TABLE kimono_inventory (
        store_id text NOT NULL REFERENCES stores(id),
        kimono_id text NOT NULL REFERENCES kimonos(id),
        quantity integer NOT NULL CHECK (quantity >= 0),
        PRIMARY KEY (store_id, kimono_id)
    )""",
    """CREATE TABLE belt_inventory (
        store_id text NOT NULL REFERENCES stores(id),
        belt_id text NOT NULL REFERENCES belts(id),
        quantity integer NOT NULL CHECK (quantity >= 0),
        PRIMARY KEY (store_id, belt_id)
    )""",
    """CREATE TABLE slots (
        id text PRIMARY KEY,
        store_id text NOT NULL REFERENCES stores(id),
        date date NOT NULL,
        start_time time NOT NULL,
        capacity integer NOT NULL CHECK (capacity >= 0),
        is_active boolean NOT NULL DEFAULT true,
        UNIQUE (store_id, date, start_time)
    )""",
    "CREATE INDEX ix_slots_date_store ON slots (date, store_id)",
]


def upgrade():
    for sql in DDL:
        op.execute(sql)


def downgrade():
    for name in (
        'slots', 'belt_inventory', 'kimono_inventory', 'plan_photography_options',
        'plan_belts', 'photography_option_stores', 'plan_stores', 'plans',
        'photography_options', 'belts', 'kimonos', 'stores',
    ):
        op.drop_table(name)
