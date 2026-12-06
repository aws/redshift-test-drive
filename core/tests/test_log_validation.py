import unittest

from core.replay.connections_parser import Log
from core.util.log_validation import (
    is_duplicate,
    get_logs_in_range,
    is_valid_log,
    remove_line_comments,
    has_executable_text,
    external_schema_pattern,
    references_external_schema,
    copy_s3_location,
    unload_s3_location,
)
import os
import datetime
import json
from dateutil.parser import parse

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))


def ts(timestamp_str):
    return parse(timestamp_str).replace(tzinfo=datetime.timezone.utc)


def mock_parse_cloudwatch_logs(start_time, end_time, config):
    return "testCloudwatch"


def mock_get_s3_logs(log_bucket, log_prefix, start_time, end_time):
    return {}, {}, {}, {}


def mock_get_local_logs(log_directory_path, start_time, end_time):
    return {}, {}, {}, {}


class TestIsValidLog(unittest.TestCase):
    def test_with_username_rdsdb(self):
        log = Log()
        log.username = "rdsdb"
        self.assertFalse(
            is_valid_log(
                log,
                datetime.datetime.fromisoformat("2023-01-10T13:59:27+00:00"),
                datetime.datetime.fromisoformat("2023-01-03T16:59:27+00:00"),
            )
        )

    def test_with_start_time_after_record_time(self):
        log = Log()
        log.username = "test"
        log.record_time = datetime.datetime.fromisoformat("2023-01-10T12:59:27+00:00")
        self.assertFalse(
            is_valid_log(
                log,
                datetime.datetime.fromisoformat("2023-01-10T13:59:27+00:00"),
                datetime.datetime.fromisoformat("2023-01-03T16:59:27+00:00"),
            )
        )

    def test_with_end_time_before_record_time(self):
        log = Log()
        log.username = "test"
        log.record_time = datetime.datetime.fromisoformat("2023-01-15T17:59:27+00:00")
        self.assertFalse(
            is_valid_log(
                log,
                datetime.datetime.fromisoformat("2023-01-10T13:59:27+00:00"),
                datetime.datetime.fromisoformat("2023-01-13T16:59:27+00:00"),
            )
        )

    def test_with_text_containing_problem_keywords(self):
        log = Log()
        log.username = "test"
        log.record_time = datetime.datetime.fromisoformat("2023-01-10T14:59:27+00:00")
        log.text = "UNLISTEN *"
        self.assertFalse(
            is_valid_log(
                log,
                datetime.datetime.fromisoformat("2023-01-10T13:59:27+00:00"),
                datetime.datetime.fromisoformat("2023-01-13T16:59:27+00:00"),
            )
        )

    def test_with_text_containing_potential_problem_keywords(self):
        log = Log()
        log.username = "test"
        log.record_time = datetime.datetime.fromisoformat("2023-01-10T14:59:27+00:00")
        log.text = "BIND"
        self.assertFalse(
            is_valid_log(
                log,
                datetime.datetime.fromisoformat("2023-01-10T13:59:27+00:00"),
                datetime.datetime.fromisoformat("2023-01-13T16:59:27+00:00"),
            )
        )

    def test_with_parameter_markers_incorrect_query(self):
        log = Log()
        log.username = "test"
        log.record_time = datetime.datetime.fromisoformat("2023-01-10T14:59:27+00:00")
        log.text = "PREPARE fooplan (int, text, bool, numeric) AS INSERT INTO foo VALUES($1, $2, $3, $4);EXECUTE fooplan(1, 'Hunter Valley', 't', 200.00);--test"
        self.assertFalse(
            is_valid_log(
                log,
                datetime.datetime.fromisoformat("2023-01-10T13:59:27+00:00"),
                datetime.datetime.fromisoformat("2023-01-13T16:59:27+00:00"),
            )
        )

    def test_with_parameter_markers_correct_query(self):
        log = Log()
        log.username = "test"
        log.record_time = datetime.datetime.fromisoformat("2023-01-10T14:59:27+00:00")
        log.text = "SELECT * FROM id;"
        self.assertTrue(
            is_valid_log(
                log,
                datetime.datetime.fromisoformat("2023-01-10T13:59:27+00:00"),
                datetime.datetime.fromisoformat("2023-01-13T16:59:27+00:00"),
            )
        )


class TestLineComments(unittest.TestCase):
    def test_single_line_comments(self):
        query = remove_line_comments("SELECT * FROM Customers-- WHERE City='Berlin';")
        self.assertEqual(query, "SELECT * FROM Customers")

    def test_multi_line_comments(self):
        query = remove_line_comments(
            "SELECT * FROM Customers --WHERE city='Berlin'\n SELECT * FROM Users --WHERE city='Berlin'\n SELECT * FROM Cyclists;"
        )
        self.assertEqual(
            query, "SELECT * FROM Customers \n SELECT * FROM Users \n SELECT * FROM Cyclists;"
        )


class TestIsDuplicate(unittest.TestCase):
    def test_is_duplicate(self):
        query1 = "/*test*/ select 1 "
        query2 = "select 1;"
        query3 = "/*test*/ select 1 "
        query4 = "select /*test*/ 1"
        query5 = "create temp table x"
        query6 = "create temporary table x;"

        self.assertEqual(True, is_duplicate(query1, query3))
        self.assertEqual(False, is_duplicate(query1, query2))
        self.assertEqual(False, is_duplicate(query1, query4))
        self.assertEqual(False, is_duplicate(query2, query4))
        self.assertEqual(True, is_duplicate(query5, query6))


class TestGetLogsInRange(unittest.TestCase):
    def setUp(self):
        pass

    def test_get_logs_in_range_startRangeSpecified(self):
        with open(os.path.join(CURRENT_DIR, "support_files/audit_objects.json"), "r") as fp:
            audit_objects = json.load(fp)
            # start range specified
            files = get_logs_in_range(audit_objects, ts("2021-07-18T00:53"), None)
            self.assertEqual(len(files), len(audit_objects))

    def test_get_logs_in_range_startRangeSpecifiedWithSecondFile(self):
        with open(os.path.join(CURRENT_DIR, "support_files/audit_objects.json"), "r") as fp:
            audit_objects = json.load(fp)
            # start range using second file
            files = get_logs_in_range(audit_objects, ts("2021-07-18T01:53:01"), None)
            self.assertEqual(len(files), len(audit_objects) - 1)
            self.assertEqual(
                files[0],
                "770841116522/longzone-2021-07-19-05-58-48-redshift-team/raw/audit_logs/2021/07/18/770841116522_redshift_us-east-1_longzone_connectionlog_2021-07-18T01:53.gz",
            )

    def test_get_logs_in_range_startRangeSpecifiedUsingLastFile(self):
        with open(os.path.join(CURRENT_DIR, "support_files/audit_objects.json"), "r") as fp:
            audit_objects = json.load(fp)

            # start range using last file
            files = get_logs_in_range(audit_objects, ts("2021-07-20T16:53:01"), None)
            self.assertEqual(len(files), 0)

    def test_get_logs_in_range_bothStartAndEndTimeSpecified(self):
        with open(os.path.join(CURRENT_DIR, "support_files/audit_objects.json"), "r") as fp:
            audit_objects = json.load(fp)
            # both specified
            files = get_logs_in_range(
                audit_objects, ts("2021-07-19T15:50"), ts("2021-07-19T18:55")
            )
            self.assertEqual(len(files), 6)
            self.assertEqual(
                files[0],
                "770841116522/longzone-2021-07-19-05-58-48-redshift-team/raw/audit_logs/2021/07/19/770841116522_redshift_us-east-1_longzone_connectionlog_2021-07-19T14:53.gz",
            )

    def test_get_logs_in_range_beforeRange(self):
        with open(os.path.join(CURRENT_DIR, "support_files/audit_objects.json"), "r") as fp:
            audit_objects = json.load(fp)

            # before range
            files = get_logs_in_range(
                audit_objects, ts("2021-07-15T15:50"), ts("2021-07-15T18:55")
            )
            self.assertEqual(len(files), 0)

    def test_get_logs_in_range_afterRange(self):
        with open(os.path.join(CURRENT_DIR, "support_files/audit_objects.json"), "r") as fp:
            audit_objects = json.load(fp)
            # after range
            files = get_logs_in_range(
                audit_objects, ts("2021-08-15T15:50"), ts("2021-08-15T18:55")
            )
            self.assertEqual(len(files), 0)

    def test_get_logs_in_range_allFilesRead_noTimeRangeSpecified(self):
        with open(os.path.join(CURRENT_DIR, "support_files/audit_objects.json"), "r") as fp:
            audit_objects = json.load(fp)
            # all files read if no time range specified
            files = get_logs_in_range(audit_objects, None, None)
            self.assertEqual(len(files), len(audit_objects))


if __name__ == "__main__":
    unittest.main()


class TestHasExecutableText(unittest.TestCase):
    """has_executable_text() decides whether an entry holds a statement at all. It must
    reject the repeated cursor FETCH lines the extract parser comments out (with or
    without the trailing newline the audit log carries) and accept every real statement,
    including one with "--" inside a string literal."""

    def test_nothing_to_execute(self):
        for text in [
            "",
            None,
            "   \n",
            ";",
            "--FETCH 100 FROM c1;",
            "--fetch 100 from c1;\n",
            "-- first line\n-- second line\n",
            "/* only a block comment */",
            "/* block */ -- then a line comment\n;",
        ]:
            with self.subTest(text=text):
                self.assertFalse(has_executable_text(text))

    def test_statements_are_executable(self):
        for text in [
            "FETCH 100 FROM c1;",
            "select 1 -- trailing comment",
            "-- leading comment\nselect 1;",
            "/* block */ select 1;",
            "select 'a--b' as x;",
            "insert into t values ('--');",
        ]:
            with self.subTest(text=text):
                self.assertTrue(has_executable_text(text))

    def test_remove_line_comments_truncates_quoted_dashes(self):
        # Documents why the extractor no longer rewrites statements with this function.
        self.assertEqual(remove_line_comments("select 'a--b' as x;"), "select 'a")


class TestReferencesExternalSchema(unittest.TestCase):
    def setUp(self):
        self.pattern = external_schema_pattern(["ext_sales", "spectrum_logs", "web"])

    def check(self, text):
        return references_external_schema(text, self.pattern)

    def test_schema_qualified_reference(self):
        self.assertTrue(self.check("select * from ext_sales.orders where id = 1"))
        self.assertTrue(self.check("insert into t select a from spectrum_logs.clicks"))

    def test_case_insensitive(self):
        self.assertTrue(self.check("SELECT * FROM EXT_SALES.ORDERS"))
        self.assertTrue(self.check("select * from Web.Visits"))

    def test_quoted_identifiers(self):
        self.assertTrue(self.check('select * from "ext_sales"."orders"'))
        self.assertTrue(self.check('select * from "Web" . "visits"'))

    def test_database_qualified_reference(self):
        self.assertTrue(self.check("select * from prod.ext_sales.orders"))

    def test_name_inside_longer_identifier_does_not_match(self):
        self.assertFalse(self.check("select * from web_vw.visits"))
        self.assertFalse(self.check("select * from ext_sales_archive.orders"))
        self.assertFalse(self.check("select * from myweb.visits"))

    def test_name_not_used_as_qualifier_does_not_match(self):
        self.assertFalse(self.check("select 'web' as name, count(*) from visits"))
        self.assertFalse(self.check("select * from pg_namespace where nspname = 'ext_sales'"))
        self.assertFalse(self.check("select web, ext_sales from report"))

    def test_empty_inputs(self):
        self.assertIsNone(external_schema_pattern(None))
        self.assertIsNone(external_schema_pattern([]))
        self.assertIsNone(external_schema_pattern(["", "  "]))
        self.assertFalse(references_external_schema("select * from web.visits", None))
        self.assertFalse(self.check(""))
        self.assertFalse(self.check(None))


class TestS3Locations(unittest.TestCase):
    GAPS = [" ", "  ", "\t", "\n", "\r\n    ", ""]

    def test_copy_location_with_any_whitespace_before_the_path(self):
        for gap in self.GAPS:
            with self.subTest(gap=gap):
                text = f"copy web.visits FROM{gap}'s3://mybucket/visits/' iam_role '' csv"
                self.assertEqual(copy_s3_location(text), "s3://mybucket/visits/")

    def test_unload_location_with_any_whitespace_before_the_path(self):
        for gap in self.GAPS:
            with self.subTest(gap=gap):
                text = f"unload ('select * from web.visits') TO{gap}'s3://mybucket/out/'"
                self.assertEqual(unload_s3_location(text), "s3://mybucket/out/")

    def test_no_s3_path(self):
        self.assertIsNone(copy_s3_location("select * from web.visits"))
        self.assertIsNone(copy_s3_location("copy web.visits from 'emr://cluster/part*'"))
        self.assertIsNone(unload_s3_location("select 1 into visits_copy"))
        self.assertIsNone(copy_s3_location(""))
        self.assertIsNone(unload_s3_location(None))
