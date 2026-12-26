-- Products entered in the dashboard, for indicators whose product settings are not readable over Modbus.
-- The operator selects the running product per machine; the collector stamps it on each weighing.

CREATE TABLE product (
    id          serial PRIMARY KEY,
    name        text          NOT NULL CHECK (btrim(name) <> ''),
    target_g    numeric(12,4) NOT NULL CHECK (target_g > 0),
    hihi_g      numeric(12,4),
    hi_g        numeric(12,4),
    lo_g        numeric(12,4),
    lolo_g      numeric(12,4),
    active      boolean       NOT NULL DEFAULT true,   -- false = removed from the list, kept for history
    updated_at  timestamptz   NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX product_name_uq ON product (lower(name)) WHERE active;

-- A selected product becomes a product_setting row (group_no 0, product_no = product.id), so changing its target or
-- limits starts a new row and older weighings keep the values they were made with.
ALTER TABLE product_setting ADD COLUMN catalog_id integer REFERENCES product (id);

ALTER TABLE machine
    ADD COLUMN manual_product      boolean NOT NULL DEFAULT false,   -- written by the collector from its config
    ADD COLUMN selected_product_id integer REFERENCES product (id),
    ADD COLUMN selected_setting_id integer REFERENCES product_setting (id);
