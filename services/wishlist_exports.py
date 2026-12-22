"""Build downloadable workbooks without writing request data to disk."""

from io import BytesIO

from flask import send_file
import pandas as pd


def excel_download(columns, filename):
    # @spec VW-FEED-016
    workbook = BytesIO()
    pd.DataFrame(columns).to_excel(workbook, index=False)
    workbook.seek(0)
    return send_file(workbook, as_attachment=True, download_name=filename)
