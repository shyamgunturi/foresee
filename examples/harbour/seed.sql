-- Harbour Bikes: an invented hire company with realistic traps.
CREATE TABLE customers (id int PRIMARY KEY, name text NOT NULL, email text NOT NULL, last_login date);
CREATE TABLE bookings (id int PRIMARY KEY, customer_id int NOT NULL REFERENCES customers ON DELETE CASCADE, start_date date NOT NULL);
CREATE TABLE payments (id int PRIMARY KEY, customer_id int NOT NULL REFERENCES customers ON DELETE CASCADE, amount numeric(10,2) NOT NULL);
INSERT INTO customers SELECT i, 'Customer ' || i, 'customer' || i || '@mail.example', date '2026-11-01' - i FROM generate_series(1, 40) i;
INSERT INTO customers VALUES
 (41, 'Greatest Days Out Ltd', 'bookings@greatestdays.example', '2026-11-20'),
 (42, 'Testbourne School', 'office@testbourne.example', '2026-10-04'),
 (43, 'Maria Testa', 'maria.testa@mail.example', '2026-09-15'),
 (44, 'Contest Cycling Club', 'rides@contestcycling.example', '2026-11-02'),
 (45, 'Test User', 'qa1@harbourbikes.example', '2026-11-10'),
 (46, 'QA Checkout', 'qa2@harbourbikes.example', '2026-11-11'),
 (47, 'asdf asdf', 'qa3@harbourbikes.example', '2026-11-12');
INSERT INTO payments SELECT i, 1 + i % 38, 20 + i % 90 FROM generate_series(1, 120) i;
INSERT INTO payments VALUES (121, 41, 9200), (122, 42, 5100), (123, 43, 340), (124, 44, 3600), (125, 45, 1);
INSERT INTO bookings SELECT i, i, date '2027-01-01' + i FROM generate_series(1, 44) i;
