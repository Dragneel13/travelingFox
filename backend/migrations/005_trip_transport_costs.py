"""Add saved transport cost details and a wishlist trip status."""


def apply(conn):
    # The original inline constraint is named trips_status_check by PostgreSQL.
    conn.execute("ALTER TABLE public.trips DROP CONSTRAINT IF EXISTS trips_status_check")
    conn.execute("""
      ALTER TABLE public.trips
        ADD CONSTRAINT trips_status_check
          CHECK (status IN ('planned','wishlisted','completed','cancelled')),
        ADD COLUMN IF NOT EXISTS transport_mode TEXT,
        ADD COLUMN IF NOT EXISTS estimated_transport_cost_inr NUMERIC(10,2),
        ADD COLUMN IF NOT EXISTS actual_transport_cost_inr NUMERIC(10,2),
        ADD COLUMN IF NOT EXISTS other_costs_inr NUMERIC(10,2) NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS fare_estimate_source TEXT
    """)
    conn.execute("""
      ALTER TABLE public.trips
        ADD CONSTRAINT trips_transport_mode_check
          CHECK (transport_mode IS NULL OR transport_mode IN ('pmpml_bus','custom_estimate')),
        ADD CONSTRAINT trips_costs_nonnegative_check
          CHECK (
            (estimated_transport_cost_inr IS NULL OR estimated_transport_cost_inr >= 0) AND
            (actual_transport_cost_inr IS NULL OR actual_transport_cost_inr >= 0) AND
            other_costs_inr >= 0
          )
    """)
