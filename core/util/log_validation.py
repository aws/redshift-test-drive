"""
log_validation..py
====================================
This module validates the logs parsed by auditlogs_parsing.py
"""

import dateutil.parser
import datetime
import re


def is_valid_log(log, start_time, end_time):
    """If query doesn't contain problem statements, saves it."""
    problem_keywords = [
        "INTERNAL QUERY */",
        "DEALLOCATE pdo_stmt_",
        "UNLISTEN *",
        "context: SQL",
        "ERROR:",
        "CONTEXT:  SQL",
        "show ",
        "Undoing transaction",
        "Undo on",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "volt_",
        "pg_temp_",
    ]

    potential_problem_keywords = ["BIND"]

    not_problem_keywords = ["BINDING"]

    if log.username == "rdsdb":
        return False

    if start_time and log.record_time < start_time:
        return False

    if end_time and log.record_time > end_time:
        return False

    if any(word in log.text for word in problem_keywords):
        return False

    if any(word in log.text for word in potential_problem_keywords) and not any(
        word in log.text for word in not_problem_keywords
    ):
        return False

    # filter internal statement rewrites with parameter markers
    if re.search("\$\d", log.text):
        # remove \$\d in string literals ( select '$1' ) or comment blocks ( */ $1 */ )
        text_without_valid_parameter_markers = re.sub(
            """'.*\\$\\d.*'|\\/\\*.*\\$\\d.*\\*\\/""", "", log.text, flags=re.DOTALL
        )
        # remove \$\d in single line quotes ( -- $1 )
        if "--" in log.text:
            text_without_valid_parameter_markers = re.sub(
                "^\s*--.*\$\d", "", text_without_valid_parameter_markers
            )
        # if there are still parameter markers remaining after removing them from valid cases, the query text is invalid
        if re.search("\$\d", text_without_valid_parameter_markers):
            return False

    return True


def is_duplicate(first_query_text, second_query_text):
    dedupe_these = [
        "set",
        "select",
        "create",
        "delete",
        "update",
        "insert",
        "copy",
        "unload",
        "with",
    ]

    first_query_text = first_query_text.strip()
    second_query_text = second_query_text.strip()
    first_query_text_no_semi = first_query_text.replace(";", "")
    second_query_tex_no_semi = second_query_text.replace(";", "")
    second_query_comment_removed = second_query_text
    first_query_comment_removed = first_query_text
    if second_query_text.startswith("/*"):
        second_query_comment_removed = second_query_text[
            second_query_text.find("*/") + 2 : len(second_query_text)
        ].strip()
    if first_query_text.startswith("/*"):
        first_query_comment_removed = first_query_text[
            second_query_text.find("*/") + 2 : len(first_query_text)
        ].strip()
    return (
        (
            first_query_text_no_semi == second_query_tex_no_semi
            and any(second_query_comment_removed.startswith(word) for word in dedupe_these)
        )
        or (
            (second_query_comment_removed.lower().startswith("create"))
            and (first_query_comment_removed.lower().startswith("create"))
            and second_query_comment_removed.endswith(";")
        )
        or (
            (second_query_comment_removed.lower().startswith("drop"))
            and (first_query_comment_removed.lower().startswith("drop"))
            and second_query_comment_removed.endswith(";")
        )
        or (
            (second_query_comment_removed.lower().startswith("alter"))
            and (first_query_comment_removed.lower().startswith("alter"))
            and second_query_comment_removed.endswith(";")
        )
    )


def get_logs_in_range(audit_objects, start_time, end_time):
    start_idx = None
    end_idx = None
    filenames = []
    for index, log in list(enumerate(audit_objects)):
        filename = log["Key"].split("/")[-1]
        file_datetime = dateutil.parser.parse(filename.split("_")[-1][:-3].replace("_", ":")).replace(
            tzinfo=datetime.timezone.utc
        )
        if start_time and file_datetime < start_time:
            continue

        if end_time and file_datetime > end_time:
            # make sure we've started
            if len(filenames) > 0:
                filenames.append(log["Key"])
            break

        # start with one before the first file to make sure we capture everything
        if len(filenames) == 0 and index > 0:
            filenames.append(audit_objects[index - 1]["Key"])

        filenames.append(log["Key"])

    return filenames


def remove_line_comments(query):
    removed_string = query
    prev_location = 0

    while True:
        line_comment_begin = removed_string.find("--", prev_location)
        prev_location = line_comment_begin

        # no more comments to find
        if line_comment_begin == -1:
            break

        # found_comment = True
        linebreak = removed_string.find("\n", line_comment_begin)
        start_comment = removed_string.find(
            "/*",
            line_comment_begin,
            linebreak if linebreak != -1 else len(removed_string),
        )
        end_comment = removed_string.find(
            "*/",
            line_comment_begin,
            linebreak if linebreak != -1 else len(removed_string),
        )

        if linebreak != -1:
            if start_comment == -1 and end_comment != -1:
                # if line comment is between start and end, then remove until end of comment
                removed_string = removed_string[:line_comment_begin] + removed_string[end_comment:]
            else:
                # else remove up the end of line
                removed_string = removed_string[:line_comment_begin] + removed_string[linebreak:]
        else:
            # reached end of query
            if start_comment == -1 and end_comment != -1:
                # if line comment is between start and end, then remove until end of comment

                removed_string = removed_string[:line_comment_begin] + removed_string[end_comment:]
            else:
                # else remove up the end of line
                removed_string = removed_string[:line_comment_begin]

    return removed_string


def has_executable_text(text):
    """True when the text holds anything a database could execute.

    Whitespace, ``;``, ``-- ...`` line comments and ``/* ... */`` block comments do
    not count. The scan stops at the first other character, so a ``--`` inside a
    string literal is never reached. Never rewrites the statement (unlike
    ``remove_line_comments``, which truncates ``'a--b'`` to ``'a``).
    """
    if not text:
        return False
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace() or c == ";":
            i += 1
        elif text.startswith("--", i):
            newline = text.find("\n", i)
            if newline == -1:
                return False
            i = newline + 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end == -1:
                return False
            i = end + 2
        else:
            return True
    return False


def external_schema_pattern(schemas):
    """Compiles a case-insensitive matcher for schema.table references to the given schemas."""
    names = [s.strip().strip('"') for s in (schemas or []) if s and s.strip().strip('"')]
    if not names:
        return None
    alternatives = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    # schema name used as a qualifier, optionally quoted, not part of a longer identifier
    return re.compile(
        r'(?<![A-Za-z0-9_$])"?(?:' + alternatives + r')"?\s*\.\s*"?[A-Za-z_]',
        re.IGNORECASE,
    )


def references_external_schema(text, pattern):
    """True if the statement references one of the external schemas."""
    if not text or pattern is None:
        return False
    return pattern.search(text) is not None


# FROM 's3://...' and TO 's3://...' with any whitespace, or none, before the path
copy_s3_pattern = re.compile(r"from\s*'(s3:[^']*)", re.IGNORECASE)
unload_s3_pattern = re.compile(r"to\s*'(s3:[^']*)", re.IGNORECASE)
copy_keyword_pattern = re.compile(r"copy\s", re.IGNORECASE)


def copy_s3_location(text):
    """Returns the S3 location a statement reads FROM, or None."""
    match = copy_s3_pattern.search(text) if text else None
    return match.group(1) if match else None


def unload_s3_location(text):
    """Returns the S3 location a statement writes TO, or None."""
    match = unload_s3_pattern.search(text) if text else None
    return match.group(1) if match else None
