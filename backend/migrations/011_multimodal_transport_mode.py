"""Allow multi_modal transport mode alongside single-mode estimates on saved trips."""


def apply(conn):
    conn.execute("ALTER TABLE public.trips DROP CONSTRAINT IF EXISTS trips_transport_mode_check")
    conn.execute("""
      ALTER TABLE public.trips
        ADD CONSTRAINT trips_transport_mode_check
          CHECK (transport_mode IS NULL OR transport_mode IN (
            'pmpml_bus','metered_auto','metered_taxi','custom_estimate','multi_modal'
          ))
    """)
