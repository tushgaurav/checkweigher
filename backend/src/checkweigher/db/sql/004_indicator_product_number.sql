-- Follow the product selected on the indicator: it reports group / product number over Modbus even when its other
-- product settings are not readable. Products in the list carry the number they have on the indicator.

ALTER TABLE product
    ADD COLUMN indicator_group_no   smallint,
    ADD COLUMN indicator_product_no smallint,
    ADD CONSTRAINT product_indicator_no_ck CHECK ((indicator_group_no IS NULL) = (indicator_product_no IS NULL));

CREATE UNIQUE INDEX product_indicator_no_uq ON product (indicator_group_no, indicator_product_no) WHERE active;

-- Number the indicator currently reports; NULL when it is not being read.
ALTER TABLE machine_status
    ADD COLUMN indicator_group_no   smallint,
    ADD COLUMN indicator_product_no smallint;
