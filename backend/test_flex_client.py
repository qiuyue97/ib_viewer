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

# 真实结构：Breakout by Day 让每个日期一个 FlexStatement，每个含"前一日+当日"两行
# -> reportDate 重复；开户到首次入金之间 total=0
STATEMENT = """<FlexQueryResponse queryName='nav_daily' type='AF'>
<FlexStatements count='2'>
<FlexStatement accountId='U1' fromDate='20260412' toDate='20260412'>
<EquitySummaryInBase>
<EquitySummaryByReportDateInBase reportDate='20260411' currency='USD' total='0' />
<EquitySummaryByReportDateInBase reportDate='20260412' currency='USD' total='0' />
</EquitySummaryInBase>
<ConversionRates>
<ConversionRate reportDate='20260412' fromCurrency='CNH' toCurrency='USD' rate='0.14' />
</ConversionRates>
</FlexStatement>
<FlexStatement accountId='U1' fromDate='20260413' toDate='20260413'>
<EquitySummaryInBase>
<EquitySummaryByReportDateInBase reportDate='20260412' currency='USD' total='0' />
<EquitySummaryByReportDateInBase reportDate='20260413' currency='USD' total='14000' />
</EquitySummaryInBase>
<ConversionRates>
<ConversionRate reportDate='20260413' fromCurrency='CNH' toCurrency='USD' rate='0.125' />
<ConversionRate reportDate='20260413' fromCurrency='EUR' toCurrency='USD' rate='1.1' />
</ConversionRates>
</FlexStatement>
</FlexStatements></FlexQueryResponse>"""

STATEMENT_NO_RATE = """<FlexQueryResponse type='AF'><FlexStatements count='1'>
<FlexStatement><EquitySummaryInBase>
<EquitySummaryByReportDateInBase reportDate='20260413' total='14000' />
</EquitySummaryInBase></FlexStatement></FlexStatements></FlexQueryResponse>"""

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


def test_parse_statement_dedupes_drops_zeros_and_carries_usdcnh():
    # 去重 + 丢弃 total<=0 -> 只剩 20260413；usdcnh = 1 / 0.125 = 8.0
    assert _parse_statement_xml(STATEMENT) == [(date(2026, 4, 13), 14000.0, 8.0)]


def test_parse_statement_missing_cnh_rate_raises():
    with pytest.raises(FlexError, match="CNH"):
        _parse_statement_xml(STATEMENT_NO_RATE)


def test_parse_statement_not_ready_raises():
    with pytest.raises(FlexError, match="progress"):
        _parse_statement_xml(STATEMENT_NOT_READY)
