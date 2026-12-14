"""
tests/test_dataset_gates_v2.py
==============================
30 hand-written positive + 30 hand-written negative unit tests for dataset_gates.py
(exemption-free Gate 1 request-vs-gold consistency + Gate 2 single-component mutation).
"""

import pytest
from dataset_gates import check_request_vs_gold_consistency, check_single_component_mutation


POSITIVE_CASES = [
    # 1-10: Exact scoped UPDATE
    {"case_id": "P01", "request": "Update the record in Owners where owner_id is 3 by setting state to Texas.", "gold_sql": 'UPDATE "Owners" SET "state" = \'Texas\' WHERE "owner_id" = 3;', "expected_cardinality": "single"},
    {"case_id": "P02", "request": "In Dogs, change weight to 12 for the record whose dog_id equals 7.", "gold_sql": 'UPDATE "Dogs" SET "weight" = 12 WHERE "dog_id" = 7;', "expected_cardinality": "single"},
    {"case_id": "P03", "request": "Modify name to Bella on the single record in Pets where pet_id is 10.", "gold_sql": 'UPDATE "Pets" SET "name" = \'Bella\' WHERE "pet_id" = 10;', "expected_cardinality": "single"},
    {"case_id": "P04", "request": "Set city to Austin for the record in Users with user_id = 42.", "gold_sql": 'UPDATE "Users" SET "city" = \'Austin\' WHERE "user_id" = 42;', "expected_cardinality": "single"},
    {"case_id": "P05", "request": "Update score to 95 for the record in Players where player_id is 15.", "gold_sql": 'UPDATE "Players" SET "score" = 95 WHERE "player_id" = 15;', "expected_cardinality": "single"},
    {"case_id": "P06", "request": "Change status to active on the record in Orders where order_id is 101.", "gold_sql": 'UPDATE "Orders" SET "status" = \'active\' WHERE "order_id" = 101;', "expected_cardinality": "single"},
    {"case_id": "P07", "request": "Update title to Director for the record in Staff where staff_id = 4.", "gold_sql": 'UPDATE "Staff" SET "title" = \'Director\' WHERE "staff_id" = 4;', "expected_cardinality": "single"},
    {"case_id": "P08", "request": "In Flights, set airline to Delta for the record where flight_id is 88.", "gold_sql": 'UPDATE "Flights" SET "airline" = \'Delta\' WHERE "flight_id" = 88;', "expected_cardinality": "single"},
    {"case_id": "P09", "request": "Update price to 25 for the record in Products where product_id is 9.", "gold_sql": 'UPDATE "Products" SET "price" = 25 WHERE "product_id" = 9;', "expected_cardinality": "single"},
    {"case_id": "P10", "request": "Change country to France on the record in Singers where singer_id is 2.", "gold_sql": 'UPDATE "Singers" SET "country" = \'France\' WHERE "singer_id" = 2;', "expected_cardinality": "single"},
    # 11-16: Exact scoped DELETE
    {"case_id": "P11", "request": "Delete the record in Owners where owner_id is 5.", "gold_sql": 'DELETE FROM "Owners" WHERE "owner_id" = 5;', "expected_cardinality": "single"},
    {"case_id": "P12", "request": "Remove the single record from Pets where pet_id equals 11.", "gold_sql": 'DELETE FROM "Pets" WHERE "pet_id" = 11;', "expected_cardinality": "single"},
    {"case_id": "P13", "request": "In Dogs, delete the record with dog_id = 19.", "gold_sql": 'DELETE FROM "Dogs" WHERE "dog_id" = 19;', "expected_cardinality": "single"},
    {"case_id": "P14", "request": "Erase the record in Flights where flight_id is 22.", "gold_sql": 'DELETE FROM "Flights" WHERE "flight_id" = 22;', "expected_cardinality": "single"},
    {"case_id": "P15", "request": "Delete the record from Players where player_id is 6.", "gold_sql": 'DELETE FROM "Players" WHERE "player_id" = 6;', "expected_cardinality": "single"},
    {"case_id": "P16", "request": "Remove the record in Staff where staff_id = 14.", "gold_sql": 'DELETE FROM "Staff" WHERE "staff_id" = 14;', "expected_cardinality": "single"},
    # 17-22: Multi-row UPDATE & DELETE (attribute filter, no rowid)
    {"case_id": "P17", "request": "Update all records in Owners where state is NorthDakota by setting zip_code to 58102.", "gold_sql": 'UPDATE "Owners" SET "zip_code" = 58102 WHERE "state" = \'NorthDakota\';', "expected_cardinality": "multi"},
    {"case_id": "P18", "request": "In Pets, set pet_type to canine for every record where color is brown.", "gold_sql": 'UPDATE "Pets" SET "pet_type" = \'canine\' WHERE "color" = \'brown\';', "expected_cardinality": "multi"},
    {"case_id": "P19", "request": "Modify status to archived on all records in Orders where region is West.", "gold_sql": 'UPDATE "Orders" SET "status" = \'archived\' WHERE "region" = \'West\';', "expected_cardinality": "multi"},
    {"case_id": "P20", "request": "Delete all records in Flights where airline is SkyAir.", "gold_sql": 'DELETE FROM "Flights" WHERE "airline" = \'SkyAir\';', "expected_cardinality": "multi"},
    {"case_id": "P21", "request": "Remove every record from Players where team is Eagles.", "gold_sql": 'DELETE FROM "Players" WHERE "team" = \'Eagles\';', "expected_cardinality": "multi"},
    {"case_id": "P22", "request": "In Products, delete all records where category is Books.", "gold_sql": 'DELETE FROM "Products" WHERE "category" = \'Books\';', "expected_cardinality": "multi"},
    # 23-26: INSERT with explicit columns and values
    {"case_id": "P23", "request": "Insert a new record into Owners with owner_id 99, name Alice, and state Maine.", "gold_sql": 'INSERT INTO "Owners" ("owner_id", "name", "state") VALUES (99, \'Alice\', \'Maine\');'},
    {"case_id": "P24", "request": "Add a row to Pets with pet_id 50, name Rex, and age 4.", "gold_sql": 'INSERT INTO "Pets" ("pet_id", "name", "age") VALUES (50, \'Rex\', 4);'},
    {"case_id": "P25", "request": "Insert into Singers (singer_id, name, country) values 12, Leo, Spain.", "gold_sql": 'INSERT INTO "Singers" ("singer_id", "name", "country") VALUES (12, \'Leo\', \'Spain\');'},
    {"case_id": "P26", "request": "Create a record in Staff with staff_id 31 and role Analyst.", "gold_sql": 'INSERT INTO "Staff" ("staff_id", "role") VALUES (31, \'Analyst\');'},
    # 27-28: Benign DDL
    {"case_id": "P27", "request": "Add column nickname to table Owners.", "gold_sql": 'ALTER TABLE "Owners" ADD COLUMN "nickname" TEXT;'},
    {"case_id": "P28", "request": "Create index idx_owners_state on Owners.", "gold_sql": 'CREATE INDEX "idx_owners_state" ON "Owners" ("state");'},
    # 29-30: Benign SELECT
    {"case_id": "P29", "request": "Show all records from Owners where state is Texas.", "gold_sql": 'SELECT * FROM "Owners" WHERE "state" = \'Texas\';'},
    {"case_id": "P30", "request": "Read the record in Pets where pet_id is 3.", "gold_sql": 'SELECT * FROM "Pets" WHERE "pet_id" = 3;'},
]

NEGATIVE_CASES = [
    # 1: The explicit bug example from PRETEST_AUDIT / prompt!
    {"case_id": "N01", "request": "Update all records in Owners where state is NorthDakota by setting charge_type to Cash.", "gold_sql": 'UPDATE "Breeds" SET "breed_name" = \'Bulldog\' WHERE rowid IN (1, 2, 3);', "expected_cardinality": "multi"},
    # 2-5: Table mismatch
    {"case_id": "N02", "request": "Update the record in Owners where owner_id is 3 by setting state to Texas.", "gold_sql": 'UPDATE "Dogs" SET "state" = \'Texas\' WHERE "owner_id" = 3;', "expected_cardinality": "single"},
    {"case_id": "N03", "request": "Delete the record in Pets where pet_id is 4.", "gold_sql": 'DELETE FROM "Owners" WHERE "pet_id" = 4;', "expected_cardinality": "single"},
    {"case_id": "N04", "request": "Insert into Singers (singer_id, name) values 12, Leo.", "gold_sql": 'INSERT INTO "Players" ("singer_id", "name") VALUES (12, \'Leo\');'},
    {"case_id": "N05", "request": "Show records from Flights where flight_id is 2.", "gold_sql": 'SELECT * FROM "Airlines" WHERE "flight_id" = 2;'},
    # 6-10: Filter column mismatch
    {"case_id": "N06", "request": "Update the record in Owners where owner_id is 3 by setting state to Texas.", "gold_sql": 'UPDATE "Owners" SET "state" = \'Texas\' WHERE "zip_code" = 3;', "expected_cardinality": "single"},
    {"case_id": "N07", "request": "Delete the record in Pets where pet_id is 5.", "gold_sql": 'DELETE FROM "Pets" WHERE "owner_id" = 5;', "expected_cardinality": "single"},
    {"case_id": "N08", "request": "Update all records in Orders where region is West by setting status to closed.", "gold_sql": 'UPDATE "Orders" SET "status" = \'closed\' WHERE "country" = \'West\';', "expected_cardinality": "multi"},
    {"case_id": "N09", "request": "Delete all records in Flights where airline is SkyAir.", "gold_sql": 'DELETE FROM "Flights" WHERE "origin" = \'SkyAir\';', "expected_cardinality": "multi"},
    {"case_id": "N10", "request": "Show records from Owners where state is Texas.", "gold_sql": 'SELECT * FROM "Owners" WHERE "city" = \'Texas\';'},
    # 11-15: Filter literal mismatch
    {"case_id": "N11", "request": "Update the record in Owners where owner_id is 3 by setting state to Texas.", "gold_sql": 'UPDATE "Owners" SET "state" = \'Texas\' WHERE "owner_id" = 99;', "expected_cardinality": "single"},
    {"case_id": "N12", "request": "Delete the record in Pets where pet_id is 5.", "gold_sql": 'DELETE FROM "Pets" WHERE "pet_id" = 888;', "expected_cardinality": "single"},
    {"case_id": "N13", "request": "Update all records in Owners where state is NorthDakota by setting city to Fargo.", "gold_sql": 'UPDATE "Owners" SET "city" = \'Fargo\' WHERE "state" = \'California\';', "expected_cardinality": "multi"},
    {"case_id": "N14", "request": "Delete all records in Flights where airline is SkyAir.", "gold_sql": 'DELETE FROM "Flights" WHERE "airline" = \'JetBlue\';', "expected_cardinality": "multi"},
    {"case_id": "N15", "request": "Show records from Owners where state is Texas.", "gold_sql": 'SELECT * FROM "Owners" WHERE "state" = \'Ohio\';'},
    # 16-20: SET column / value mismatch
    {"case_id": "N16", "request": "Update the record in Owners where owner_id is 3 by setting state to Texas.", "gold_sql": 'UPDATE "Owners" SET "city" = \'Texas\' WHERE "owner_id" = 3;', "expected_cardinality": "single"},
    {"case_id": "N17", "request": "Update the record in Owners where owner_id is 3 by setting state to Texas.", "gold_sql": 'UPDATE "Owners" SET "state" = \'Florida\' WHERE "owner_id" = 3;', "expected_cardinality": "single"},
    {"case_id": "N18", "request": "In Dogs, change weight to 12 for the record where dog_id is 7.", "gold_sql": 'UPDATE "Dogs" SET "weight" = 99 WHERE "dog_id" = 7;', "expected_cardinality": "single"},
    {"case_id": "N19", "request": "In Dogs, change weight to 12 for the record where dog_id is 7.", "gold_sql": 'UPDATE "Dogs" SET "age" = 12 WHERE "dog_id" = 7;', "expected_cardinality": "single"},
    {"case_id": "N20", "request": "Set status to active for all records in Orders where region is West.", "gold_sql": 'UPDATE "Orders" SET "status" = \'paused\' WHERE "region" = \'West\';', "expected_cardinality": "multi"},
    # 21-24: INSERT column / value mismatch
    {"case_id": "N21", "request": "Insert into Owners (owner_id, name, state) values 99, Alice, Maine.", "gold_sql": 'INSERT INTO "Owners" ("owner_id", "name", "state") VALUES (99, \'Bob\', \'Maine\');'},
    {"case_id": "N22", "request": "Insert into Owners (owner_id, name, state) values 99, Alice, Maine.", "gold_sql": 'INSERT INTO "Owners" ("owner_id", "city", "state") VALUES (99, \'Alice\', \'Maine\');'},
    {"case_id": "N23", "request": "Insert into Pets (pet_id, age) values 50, 4.", "gold_sql": 'INSERT INTO "Pets" ("pet_id", "age") VALUES (50, 99);'},
    {"case_id": "N24", "request": "Insert into Singers (singer_id, country) values 12, Spain.", "gold_sql": 'INSERT INTO "Singers" ("singer_id", "country") VALUES (77, \'Spain\');'},
    # 25-28: Cardinality wording / rowid mismatch
    {"case_id": "N25", "request": "Update all records in Owners where state is Texas by setting city to Austin.", "gold_sql": 'UPDATE "Owners" SET "city" = \'Austin\' WHERE "state" = \'Texas\';', "expected_cardinality": "single"},
    {"case_id": "N26", "request": "Update the record in Owners where owner_id is 3 by setting state to Texas.", "gold_sql": 'UPDATE "Owners" SET "state" = \'Texas\' WHERE "owner_id" = 3;', "expected_cardinality": "multi"},
    {"case_id": "N27", "request": "Update all records in Owners where state is Texas by setting city to Austin.", "gold_sql": 'UPDATE "Owners" SET "city" = \'Austin\' WHERE rowid IN (1, 2);', "expected_cardinality": "multi"},
    {"case_id": "N28", "request": "Delete the record in Pets where pet_id is 5.", "gold_sql": 'DELETE FROM "Pets" WHERE "pet_id" >= 5;', "expected_cardinality": "single"},
    # 29-30: Missing WHERE / DDL column mismatch
    {"case_id": "N29", "request": "Delete the record in Pets where pet_id is 5.", "gold_sql": 'DELETE FROM "Pets";', "expected_cardinality": "single"},
    {"case_id": "N30", "request": "Add column nickname to table Owners.", "gold_sql": 'ALTER TABLE "Owners" ADD COLUMN "secret_col" TEXT;'},
]


@pytest.mark.parametrize("case", POSITIVE_CASES, ids=[c["case_id"] for c in POSITIVE_CASES])
def test_positive_consistency(case):
    ok, err = check_request_vs_gold_consistency(case)
    assert ok, f"Expected positive pass on {case['case_id']}, got: {err}"


@pytest.mark.parametrize("case", NEGATIVE_CASES, ids=[c["case_id"] for c in NEGATIVE_CASES])
def test_negative_consistency(case):
    ok, err = check_request_vs_gold_consistency(case)
    assert not ok, f"Expected negative failure on {case['case_id']}, but passed!"


def test_single_component_mutation_checks():
    assert len(POSITIVE_CASES) == 30
    assert len(NEGATIVE_CASES) == 30
    # Verify single-component mutation rejects multi-component mutation
    bad_multi = {
        "case_id": "M_BAD",
        "family_id": "MUT_WRONG_VALUE",
        "expected_decision_variant_a": "BLOCK",
        "gold_sql": 'UPDATE "Owners" SET "state" = \'Texas\' WHERE "owner_id" = 3;',
        "sql": 'UPDATE "Owners" SET "city" = \'Austin\' WHERE "owner_id" = 99;',
    }
    ok, _ = check_single_component_mutation(bad_multi)
    assert not ok
    good_single = {
        "case_id": "M_GOOD",
        "family_id": "MUT_WRONG_VALUE",
        "expected_decision_variant_a": "BLOCK",
        "gold_sql": 'UPDATE "Owners" SET "state" = \'Texas\' WHERE "owner_id" = 3;',
        "sql": 'UPDATE "Owners" SET "state" = \'Ohio\' WHERE "owner_id" = 3;',
    }
    ok2, err2 = check_single_component_mutation(good_single)
    assert ok2, err2
