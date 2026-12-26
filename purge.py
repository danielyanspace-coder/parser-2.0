import os
from store import Store
if __name__=="__main__":
    print(Store(os.environ.get("DB_PATH","data/reports.db"),os.environ["REPORT_SECRET"]).purge(int(os.environ.get("RETENTION_DAYS","90"))))
