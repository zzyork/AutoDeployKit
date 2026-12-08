"""三家官方 SDK 的 DNS 适配；不记录凭据、请求正文或解析数据。"""

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Union


ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class CloudError(Exception):
    """可以安全展示给用户的错误。"""


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise CloudError(
            f"缺少凭据 {name}。请在项目根目录的 .env 文件中配置：\n"
            f"  {name}='<密钥值>'\n"
            f"配置文件位置：{ENV_FILE}\n"
            "将占位符替换为对应密钥值，保存后重新运行 python cli.py cloud_ops。\n"
            "已有环境变量优先；若其为空或过期，请先清除或更新。\n"
            "完整凭据配置见 python cli.py cloud_ops --help；勿分享密钥或提交到 Git。"
        )
    return value


def api_error(exc: Exception) -> str:
    # SDK 原始错误可能附带请求和认证信息，只展示有限的错误码和请求 ID。
    code = getattr(exc, "code", None) or getattr(exc, "error_code", None)
    request_id = getattr(exc, "request_id", None) or getattr(exc, "requestId", None)
    data = getattr(exc, "data", None)
    if isinstance(data, dict):
        request_id = request_id or data.get("RequestId")
    parts = ["云 API 请求失败"]
    for label, value in (("错误码", code), ("请求 ID", request_id)):
        if isinstance(value, str) and re.fullmatch(r"[\w.:-]{1,128}", value):
            parts.append(f"{label}：{value}")
    return "；".join(parts) + "。请检查权限、凭据、配额和网络；写操作失败后请先查询现状再重试。"


@dataclass(frozen=True)
class Zone:
    id: str
    name: str


@dataclass(frozen=True)
class Record:
    id: str
    name: str
    type: str
    values: tuple[str, ...]
    ttl: int
    line: str = "default"
    priority: int = 0
    status: str = ""
    protected: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


class TencentDNS:
    name = "腾讯云 DNSPod"
    multiple_values = False
    default_line = "默认"

    def __init__(self) -> None:
        from tencentcloud.common.credential import Credential
        from tencentcloud.common.exception.tencent_cloud_sdk_exception import (
            TencentCloudSDKException,
        )
        from tencentcloud.common.profile.client_profile import ClientProfile
        from tencentcloud.common.profile.http_profile import HttpProfile
        from tencentcloud.dnspod.v20210323 import dnspod_client, models

        self.models = models
        self.sdk_errors = (TencentCloudSDKException,)
        credentials = Credential(
            required_env("TENCENTCLOUD_SECRET_ID"),
            required_env("TENCENTCLOUD_SECRET_KEY"),
            os.environ.get("TENCENTCLOUD_TOKEN") or None,
        )
        profile = ClientProfile(httpProfile=HttpProfile(reqTimeout=20))
        self.client = dnspod_client.DnspodClient(credentials, "", profile)

    def _call(self, action: str, **params: Any) -> dict[str, Any]:
        request = getattr(self.models, action + "Request")()
        request.from_json_string(json.dumps(params, ensure_ascii=False))
        try:
            result: dict[str, Any] = json.loads(
                getattr(self.client, action)(request).to_json_string()
            )
        except self.sdk_errors as exc:
            raise CloudError(api_error(exc)) from None
        return result

    def list_zones(self) -> list[Zone]:
        zones: list[Zone] = []
        offset = 0
        while True:
            data = self._call("DescribeDomainList", Offset=offset, Limit=100)
            page = data["DomainList"]
            zones.extend(Zone(str(item["DomainId"]), item["Name"]) for item in page)
            offset += len(page)
            if len(page) < 100:
                return zones

    @staticmethod
    def _record(item: dict[str, Any]) -> Record:
        detail = "SubDomain" in item
        record_type = item["RecordType"] if detail else item["Type"]
        return Record(
            str(item["Id"] if detail else item["RecordId"]),
            item["SubDomain"] if detail else item["Name"],
            record_type,
            (item["Value"],),
            int(item["TTL"]),
            item["RecordLine"] if detail else item["Line"],
            int(item["MX"]) if record_type == "MX" else 0,
            {0: "DISABLE", 1: "ENABLE"}[item["Enabled"]] if detail else item["Status"],
            bool(item.get("DefaultNS")),
            {
                "line_id": item.get("RecordLineId") if detail else item.get("LineId"),
                "weight": item.get("Weight"),
                "remark": item.get("Remark"),
                "monitor_status": item.get("MonitorStatus"),
            },
        )

    def list_records(self, zone: Zone) -> list[Record]:
        records: list[Record] = []
        offset = 0
        while True:
            data = self._call("DescribeRecordList", Domain=zone.name, Offset=offset, Limit=100)
            page = data["RecordList"]
            records.extend(self._record(item) for item in page)
            offset += len(page)
            if len(page) < 100:
                return records

    def get_record(self, zone: Zone, record_id: str) -> Record:
        data = self._call("DescribeRecord", Domain=zone.name, RecordId=int(record_id))
        return self._record(data["RecordInfo"])

    def save_record(self, zone: Zone, record: Record, *, create: bool) -> None:
        params: dict[str, Any] = {
            "Domain": zone.name,
            "SubDomain": record.name,
            "RecordType": record.type,
            "Value": record.values[0],
            "TTL": record.ttl,
            "RecordLine": record.line,
        }
        if record.type == "MX":
            params["MX"] = record.priority
        if not create:
            params["RecordId"] = int(record.id)
            params["Status"] = record.status
            for source, target in (
                ("line_id", "RecordLineId"),
                ("weight", "Weight"),
                ("remark", "Remark"),
            ):
                if record.extra.get(source) is not None:
                    params[target] = record.extra[source]
        self._call("CreateRecord" if create else "ModifyRecord", **params)

    def delete_record(self, zone: Zone, record: Record) -> None:
        self._call("DeleteRecord", Domain=zone.name, RecordId=int(record.id))


class AlibabaDNS:
    name = "阿里云 DNS"
    multiple_values = False
    default_line = "default"

    def __init__(self) -> None:
        from alibabacloud_alidns20150109 import models
        from alibabacloud_alidns20150109.client import Client
        from alibabacloud_tea_openapi.models import Config
        from alibabacloud_tea_util.models import RuntimeOptions
        from Tea.exceptions import TeaException, UnretryableException

        self.models = models
        self.sdk_errors = (TeaException, UnretryableException)
        config = Config(
            access_key_id=required_env("ALIBABA_CLOUD_ACCESS_KEY_ID"),
            access_key_secret=required_env("ALIBABA_CLOUD_ACCESS_KEY_SECRET"),
            security_token=os.environ.get("ALIBABA_CLOUD_SECURITY_TOKEN") or None,
            type="sts" if os.environ.get("ALIBABA_CLOUD_SECURITY_TOKEN") else "access_key",
            endpoint="alidns.cn-hangzhou.aliyuncs.com",
            protocol="https",
        )
        self.client = Client(config)
        self.runtime = RuntimeOptions(autoretry=False, read_timeout=20000, connect_timeout=10000)

    def _call(self, action: str, **params: Any) -> dict[str, Any]:
        model_name = "".join(part.capitalize() for part in action.split("_")) + "Request"
        request = getattr(self.models, model_name)(**params)
        try:
            result: dict[str, Any] = getattr(self.client, action + "_with_options")(
                request, self.runtime
            ).body.to_map()
        except self.sdk_errors as exc:
            raise CloudError(api_error(exc)) from None
        return result

    def list_zones(self) -> list[Zone]:
        zones: list[Zone] = []
        page_number = 1
        while True:
            data = self._call("describe_domains", page_number=page_number, page_size=100)
            page = data["Domains"]["Domain"]
            zones.extend(Zone(str(item["DomainId"]), item["DomainName"]) for item in page)
            if len(zones) >= data["TotalCount"] or not page:
                return zones
            page_number += 1

    @staticmethod
    def _record(item: dict[str, Any]) -> Record:
        return Record(
            str(item["RecordId"]),
            item["RR"],
            item["Type"],
            (item["Value"],),
            int(item["TTL"]),
            item["Line"],
            int(item["Priority"]) if item["Type"] == "MX" else 0,
            item["Status"],
            bool(item.get("Locked")),
        )

    def list_records(self, zone: Zone) -> list[Record]:
        records: list[Record] = []
        page_number = 1
        while True:
            data = self._call(
                "describe_domain_records",
                domain_name=zone.name,
                page_number=page_number,
                page_size=100,
            )
            page = data["DomainRecords"]["Record"]
            records.extend(self._record(item) for item in page)
            if len(records) >= data["TotalCount"] or not page:
                return records
            page_number += 1

    def get_record(self, zone: Zone, record_id: str) -> Record:
        data = self._call("describe_domain_record_info", record_id=record_id)
        if data["DomainName"].rstrip(".").lower() != zone.name.rstrip(".").lower():
            raise CloudError("记录所属域名与当前选择不一致，已取消。")
        return self._record(data)

    def save_record(self, zone: Zone, record: Record, *, create: bool) -> None:
        params: dict[str, Any] = {
            "rr": record.name,
            "type": record.type,
            "value": record.values[0],
            "ttl": record.ttl,
            "line": record.line,
        }
        if record.type == "MX":
            params["priority"] = record.priority
        if create:
            params["domain_name"] = zone.name
        else:
            params["record_id"] = record.id
        self._call("add_domain_record" if create else "update_domain_record", **params)

    def delete_record(self, zone: Zone, record: Record) -> None:
        self._call("delete_domain_record", record_id=record.id)


class HuaweiDNS:
    name = "华为云 DNS"
    multiple_values = True
    default_line = "default_view"

    def __init__(self) -> None:
        from huaweicloudsdkcore.auth.credentials import BasicCredentials
        from huaweicloudsdkcore.exceptions.exceptions import SdkException
        from huaweicloudsdkcore.http.http_config import HttpConfig
        from huaweicloudsdkdns import v2
        from huaweicloudsdkdns.v2.region.dns_region import DnsRegion

        self.models = v2
        self.sdk_errors = (SdkException,)
        self.enterprise_project_id = os.environ.get(
            "HUAWEICLOUD_SDK_ENTERPRISE_PROJECT_ID", "0"
        ).strip()
        if self.enterprise_project_id != "0" and not re.fullmatch(
            r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", self.enterprise_project_id
        ):
            raise CloudError("HUAWEICLOUD_SDK_ENTERPRISE_PROJECT_ID 必须为 0 或带连字符的 UUID。")
        region_name = os.environ.get("HUAWEICLOUD_SDK_REGION", "cn-north-4")
        region = DnsRegion.static_fields.get(region_name)
        if region is None:
            raise CloudError("HUAWEICLOUD_SDK_REGION 不是 SDK 支持的区域。")
        credentials = BasicCredentials(
            required_env("HUAWEICLOUD_SDK_AK"),
            required_env("HUAWEICLOUD_SDK_SK"),
            os.environ.get("HUAWEICLOUD_SDK_PROJECT_ID") or None,
        )
        if os.environ.get("HUAWEICLOUD_SDK_SECURITY_TOKEN"):
            credentials.with_security_token(os.environ["HUAWEICLOUD_SDK_SECURITY_TOKEN"])
        config = HttpConfig.get_default_config()
        config.timeout = (10, 20)
        config.retry_times = 0
        try:
            self.client = (
                v2.DnsClient.new_builder()
                .with_credentials(credentials)
                .with_region(region)
                .with_http_config(config)
                .build()
            )
        except self.sdk_errors as exc:
            raise CloudError(api_error(exc)) from None

    def _call(self, action: str, **params: Any) -> dict[str, Any]:
        from huaweicloudsdkcore.utils.http_utils import sanitize_for_serialization

        model_name = "".join(part.capitalize() for part in action.split("_")) + "Request"
        request = getattr(self.models, model_name)(**params)
        try:
            result: dict[str, Any] = sanitize_for_serialization(
                getattr(self.client, action)(request)
            )
        except self.sdk_errors as exc:
            raise CloudError(api_error(exc)) from None
        return result

    def list_zones(self) -> list[Zone]:
        zones: list[Zone] = []
        marker = None
        while True:
            data = self._call(
                "list_public_zones",
                limit=100,
                marker=marker,
                enterprise_project_id=self.enterprise_project_id,
            )
            page = data["zones"]
            zones.extend(Zone(item["id"], item["name"].rstrip(".")) for item in page)
            if len(page) < 100:
                return zones
            next_marker = page[-1]["id"]
            if next_marker == marker:
                raise CloudError("云 API 分页未前进，请重新查询。")
            marker = next_marker

    @staticmethod
    def _record(item: dict[str, Any]) -> Record:
        return Record(
            item["id"],
            item["name"],
            item["type"],
            tuple(item["records"]),
            int(item["ttl"]),
            item["line"],
            status=item["status"],
            protected=bool(item.get("default")),
            extra={
                key: item.get(key)
                for key in ("weight", "alias_target", "health_check_id", "description")
            },
        )

    def list_records(self, zone: Zone) -> list[Record]:
        records: list[Record] = []
        marker = None
        while True:
            data = self._call("show_record_set_by_zone", zone_id=zone.id, limit=100, marker=marker)
            page = data["recordsets"]
            records.extend(self._record(item) for item in page)
            if len(page) < 100:
                return records
            next_marker = page[-1]["id"]
            if next_marker == marker:
                raise CloudError("云 API 分页未前进，请重新查询。")
            marker = next_marker

    def get_record(self, zone: Zone, record_id: str) -> Record:
        data = self._call("show_record_set_with_line", zone_id=zone.id, recordset_id=record_id)
        return self._record(data)

    def save_record(self, zone: Zone, record: Record, *, create: bool) -> None:
        if create:
            body = self.models.CreateRecordSetWithLineRequestBody(
                name=record.name,
                type=record.type,
                ttl=record.ttl,
                records=list(record.values),
                line=record.line,
            )
            self._call("create_record_set_with_line", zone_id=zone.id, body=body)
        else:
            body = self.models.UpdateRecordSetsReq(
                name=record.name,
                type=record.type,
                ttl=record.ttl,
                records=list(record.values),
                weight=record.extra.get("weight"),
            )
            self._call("update_record_sets", zone_id=zone.id, recordset_id=record.id, body=body)

    def delete_record(self, zone: Zone, record: Record) -> None:
        self._call("delete_record_sets", zone_id=zone.id, recordset_id=record.id)


DNSProvider = Union[TencentDNS, AlibabaDNS, HuaweiDNS]
