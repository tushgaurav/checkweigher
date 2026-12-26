-- SKU name and line SKU of a listed product, printed on each row of the Excel export.

ALTER TABLE product
    ADD COLUMN sku_name text,   -- NULL = same as the product name
    ADD COLUMN line_sku text;
