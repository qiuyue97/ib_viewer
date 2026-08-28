from datetime import date

import pytest

from flex_client import FlexError, _parse_send_response, _parse_statement_xml

SEND_OK = """<FlexStatementResponse timestamp='x'>
<Status>Success</Status><ReferenceCode>1234567890</ReferenceCode>
<Url>https://gdcdyn.interactivebrokers.com/Universal/servlet/FlexStatementService.GetStatement</Url>
</FlexStatementResponse>"""

SEND_FAIL = """<FlexStatementResponse>
<Status>Fail</Status><ErrorCode>1012</ErrorCode>
<ErrorMessage>Token has expired.</ErrorMessage></FlexStatementResponse>"""

STATEMENT = """<FlexQueryResponse queryName='NAV' type='AF'>
<FlexStatements count='1'>
<FlexStatement accountId='U1' fromDate='20260413' toDate='20260420'>
<EquitySummaryInBase>
<EquitySummaryByReportDateInBase reportDate='20260413' cash='14000' stock='0' total='14000' />
<EquitySummaryByReportDateInBase reportDate='20260420' cash='0' stock='15400' total='15400' />
</EquitySummaryInBase>
</FlexStatement></FlexStatements></FlexQueryResponse>"""

STATEMENT_NOT_READY = """<FlexStatementResponse>
<Status>Warn</Status><ErrorCode>1019</ErrorCode>
<ErrorMessage>Statement generation in progress. Try again shortly.</ErrorMessage>
</FlexStatementResponse>"""


def test_parse_send_ok():
    ref, url = _parse_send_response(SEND_OK)
    assert ref == "1234567890"
    assert url.endswith("GetStatement")


def test_parse_send_fail_raises():
    with pytest.raises(FlexError, match="1012"):
        _parse_send_response(SEND_FAIL)


def test_parse_statement_rows():
    assert _parse_statement_xml(STATEMENT) == [
        (date(2026, 4, 13), 14000.0),
        (date(2026, 4, 20), 15400.0),
    ]


def test_parse_statement_not_ready_raises():
    with pytest.raises(FlexError, match="progress"):
        _parse_statement_xml(STATEMENT_NOT_READY)
