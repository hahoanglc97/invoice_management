"""Persist catalog, manual drafts, evidence, and append-only audit events."""

from alembic import op

revision = "0002_business_data"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE products (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        canonical_name text NOT NULL, normalized_name text NOT NULL,
        brand text, variant text, category text, barcode text,
        net_content numeric(24,6), content_unit text, base_unit text NOT NULL,
        attributes jsonb NOT NULL DEFAULT '{}', is_active boolean NOT NULL DEFAULT true,
        version bigint NOT NULL DEFAULT 1, created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CHECK ((net_content IS NULL) = (content_unit IS NULL)),
        CHECK (net_content > 0)
    );
    CREATE INDEX products_name_trgm ON products USING gin (normalized_name gin_trgm_ops);
    CREATE TABLE suppliers (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        name text NOT NULL, normalized_name text NOT NULL,
        tax_code text, phone text, address text, aliases jsonb NOT NULL DEFAULT '[]',
        notes text, is_active boolean NOT NULL DEFAULT true,
        version bigint NOT NULL DEFAULT 1, created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE product_units (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        product_id uuid NOT NULL REFERENCES products(id),
        unit_name text NOT NULL, normalized_name text NOT NULL,
        conversion_factor numeric(24,6) NOT NULL CHECK (conversion_factor > 0),
        barcode text, is_base boolean NOT NULL DEFAULT false,
        verification_status text NOT NULL DEFAULT 'verified' CHECK (verification_status IN ('candidate','verified','rejected')),
        verified_at timestamptz DEFAULT now(), is_active boolean NOT NULL DEFAULT true,
        created_at timestamptz NOT NULL DEFAULT now(),
        CHECK (verification_status <> 'verified' OR verified_at IS NOT NULL),
        CHECK (NOT is_base OR (conversion_factor = 1 AND is_active)),
        UNIQUE (product_id, id)
    );
    CREATE UNIQUE INDEX product_units_current_name ON product_units (product_id, normalized_name) WHERE is_active;
    CREATE UNIQUE INDEX product_units_base ON product_units (product_id) WHERE is_base;
    CREATE TABLE supplier_products (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        supplier_id uuid NOT NULL REFERENCES suppliers(id),
        product_id uuid NOT NULL REFERENCES products(id), product_unit_id uuid,
        supplier_product_code text, normalized_code text, supplier_product_name text NOT NULL,
        normalized_name text NOT NULL,
        verification_status text NOT NULL DEFAULT 'verified' CHECK (verification_status IN ('candidate','verified','rejected')),
        verified_at timestamptz DEFAULT now(), retired_at timestamptz,
        first_seen_at timestamptz NOT NULL DEFAULT now(), last_seen_at timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (product_id, product_unit_id) REFERENCES product_units(product_id, id),
        CHECK (verification_status <> 'verified' OR verified_at IS NOT NULL),
        UNIQUE (product_id, id)
    );
    CREATE UNIQUE INDEX supplier_products_verified_code ON supplier_products (supplier_id, normalized_code)
        WHERE verification_status = 'verified' AND retired_at IS NULL AND normalized_code IS NOT NULL;
    CREATE TABLE invoices (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), supplier_id uuid REFERENCES suppliers(id),
        invoice_number text, invoice_date date, notes text,
        subtotal_amount numeric(24,6) CHECK (subtotal_amount >= 0),
        adjustment_amount numeric(24,6), total_amount numeric(24,6) CHECK (total_amount >= 0),
        monetary_scale numeric(24,6) CHECK (monetary_scale > 0),
        printed_totals jsonb NOT NULL DEFAULT '{}', adjustment_details jsonb NOT NULL DEFAULT '{}',
        currency text NOT NULL DEFAULT 'VND' CHECK (currency = 'VND'),
        status text NOT NULL DEFAULT 'needs_review'
          CHECK (status IN ('uploaded','processing','needs_review','ready','committed','failed','voided')),
        version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX invoices_status_date ON invoices (status, invoice_date, id);
    CREATE INDEX invoices_supplier_date ON invoices (supplier_id, invoice_date, id);
    CREATE TABLE invoice_items (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), invoice_id uuid NOT NULL REFERENCES invoices(id),
        product_id uuid REFERENCES products(id), supplier_product_id uuid,
        line_number integer NOT NULL CHECK (line_number > 0),
        raw_product_name text, raw_product_code text, raw_packaging text,
        raw_quantities jsonb NOT NULL DEFAULT '[]', conversion_snapshot jsonb NOT NULL DEFAULT '[]',
        printed_unit_price numeric(24,6) CHECK (printed_unit_price >= 0),
        printed_line_amount numeric(24,6) CHECK (printed_line_amount >= 0),
        base_quantity numeric(24,6) CHECK (base_quantity > 0),
        gross_amount numeric(24,6) CHECK (gross_amount >= 0),
        discount_amount numeric(24,6) CHECK (discount_amount >= 0),
        net_amount numeric(24,6) CHECK (net_amount >= 0),
        effective_unit_price numeric GENERATED ALWAYS AS (round(net_amount / NULLIF(base_quantity, 0), 12)) STORED,
        is_free_item boolean NOT NULL DEFAULT false,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        CHECK (supplier_product_id IS NULL OR product_id IS NOT NULL),
        FOREIGN KEY (product_id, supplier_product_id) REFERENCES supplier_products(product_id, id),
        CHECK (discount_amount <= gross_amount),
        CHECK (net_amount = gross_amount - discount_amount),
        CHECK (NOT is_free_item OR (gross_amount = 0 AND net_amount = 0 AND gross_amount IS NOT NULL AND net_amount IS NOT NULL)),
        UNIQUE (invoice_id, line_number)
    );
    CREATE INDEX invoice_items_product_invoice ON invoice_items (product_id, invoice_id);
    CREATE TABLE file_assets (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), storage_key text NOT NULL UNIQUE,
        sha256 text NOT NULL UNIQUE CHECK (sha256 ~ '^[a-f0-9]{64}$' AND sha256 = storage_key),
        original_filename text NOT NULL, mime_type text NOT NULL CHECK (mime_type IN ('image/jpeg','image/png','image/webp')),
        size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 12582912),
        width integer NOT NULL CHECK (width > 0), height integer NOT NULL CHECK (height > 0),
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE invoice_pages (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), invoice_id uuid NOT NULL REFERENCES invoices(id),
        asset_id uuid NOT NULL REFERENCES file_assets(id),
        page_number integer NOT NULL CHECK (page_number > 0),
        rotation smallint NOT NULL DEFAULT 0 CHECK (rotation IN (0,90,180,270)),
        crop_bbox jsonb, transform_metadata jsonb NOT NULL DEFAULT '{}',
        created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (invoice_id, page_number)
    );
    CREATE INDEX invoice_pages_asset ON invoice_pages (asset_id);
    CREATE TABLE audit_events (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), entity_type text NOT NULL, entity_id uuid NOT NULL,
        action text NOT NULL, actor text NOT NULL, before_data jsonb, after_data jsonb, correlation_id uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX audit_events_entity ON audit_events (entity_type, entity_id, created_at);
    """)
    op.execute("""
    CREATE FUNCTION guard_invoice_draft() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF OLD.status IN ('committed', 'voided') THEN
            RAISE EXCEPTION 'official invoice is immutable' USING ERRCODE = '23514';
        END IF;
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER guard_invoice_draft BEFORE UPDATE OR DELETE ON invoices
        FOR EACH ROW EXECUTE FUNCTION guard_invoice_draft();

    CREATE FUNCTION guard_invoice_children() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE parent_id uuid; parent_status text;
    BEGIN
        IF TG_OP = 'UPDATE' AND NEW.invoice_id <> OLD.invoice_id THEN
            RAISE EXCEPTION 'invoice cannot be reassigned' USING ERRCODE = '23514';
        END IF;
        IF TG_OP = 'DELETE' THEN parent_id := OLD.invoice_id; ELSE parent_id := NEW.invoice_id; END IF;
        SELECT status INTO parent_status FROM invoices WHERE id = parent_id FOR UPDATE;
        IF parent_status IN ('committed', 'voided') THEN
            RAISE EXCEPTION 'official invoice is immutable' USING ERRCODE = '23514';
        END IF;
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER guard_invoice_items BEFORE INSERT OR UPDATE OR DELETE ON invoice_items
        FOR EACH ROW EXECUTE FUNCTION guard_invoice_children();
    CREATE TRIGGER guard_invoice_pages BEFORE INSERT OR UPDATE OR DELETE ON invoice_pages
        FOR EACH ROW EXECUTE FUNCTION guard_invoice_children();

    GRANT SELECT, INSERT, UPDATE ON products, suppliers TO invoice_app;
    GRANT SELECT, INSERT ON product_units, supplier_products, file_assets, audit_events TO invoice_app;
    GRANT UPDATE (is_active) ON product_units TO invoice_app;
    GRANT UPDATE (retired_at) ON supplier_products TO invoice_app;
    GRANT SELECT, DELETE ON invoices TO invoice_app;
    GRANT INSERT (supplier_id, invoice_number, invoice_date, notes, subtotal_amount, adjustment_amount,
                  total_amount, monetary_scale, printed_totals, adjustment_details)
        ON invoices TO invoice_app;
    GRANT UPDATE (supplier_id, invoice_number, invoice_date, notes, subtotal_amount, adjustment_amount,
                  total_amount, monetary_scale, printed_totals, adjustment_details, version, updated_at)
        ON invoices TO invoice_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON invoice_items, invoice_pages TO invoice_app;
    """)


def downgrade():
    op.execute("""
    DROP TABLE audit_events, invoice_pages, file_assets, invoice_items, invoices, supplier_products,
        product_units, suppliers, products;
    DROP FUNCTION guard_invoice_children();
    DROP FUNCTION guard_invoice_draft();
    """)
