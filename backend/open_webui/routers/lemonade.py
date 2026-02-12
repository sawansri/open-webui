import asyncio
import json
import logging
import time
import ipaddress
from typing import Optional
from urllib.parse import urlparse

import aiohttp
from aiocache import cached

from fastapi import Depends, HTTPException, Request, APIRouter
from fastapi.responses import StreamingResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask
from sqlalchemy.orm import Session

from open_webui.env import (
    MODELS_CACHE_TTL,
    AIOHTTP_CLIENT_SESSION_SSL,
    AIOHTTP_CLIENT_TIMEOUT,
    AIOHTTP_CLIENT_TIMEOUT_MODEL_LIST,
    BYPASS_MODEL_ACCESS_CONTROL,
)
from open_webui.constants import ERROR_MESSAGES
from open_webui.internal.db import get_session
from open_webui.models.models import Models
from open_webui.models.users import UserModel
from open_webui.utils.auth import get_admin_user, get_verified_user
from open_webui.utils.access_control import has_access
from open_webui.utils.misc import convert_logit_bias_input_to_json, stream_chunks_handler
from open_webui.utils.payload import apply_model_params_to_body_openai, apply_system_prompt_to_body

from open_webui.routers.openai import get_headers_and_cookies

log = logging.getLogger(__name__)


DISCOVERY_CACHE: dict[str, dict] = {}


##########################################
#
# Utility functions
#
##########################################


async def send_get_request(
    request: Request,
    url,
    key=None,
    user: UserModel = None,
    config: Optional[dict] = None,
):
    timeout = aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_MODEL_LIST)
    try:
        async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as session:
            headers, cookies = await get_headers_and_cookies(
                request, url, key, config or {}, user=user
            )
            async with session.get(
                url,
                headers=headers,
                cookies=cookies,
                ssl=AIOHTTP_CLIENT_SESSION_SSL,
            ) as response:
                return await response.json()
    except Exception as e:
        log.error(f"Connection error: {e}")
        return None


async def cleanup_response(
    response: Optional[aiohttp.ClientResponse],
    session: Optional[aiohttp.ClientSession],
):
    if response:
        response.close()
    if session:
        await session.close()


def _is_private_ipv4(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_private
    except Exception:
        return False


def _build_canonical_url(sender_ip: str, payload_url: str) -> str:
    parsed = urlparse(payload_url or "")
    port = parsed.port or 8000
    scheme = parsed.scheme or "http"
    path = parsed.path or "/api/v1/"
    if not path.endswith("/"):
        path = f"{path}/"
    return f"{scheme}://{sender_ip}:{port}{path}"


def _prune_discovery(ttl_seconds: int) -> None:
    now = time.time()
    stale_keys = [
        key
        for key, value in DISCOVERY_CACHE.items()
        if now - value.get("last_seen", 0) > ttl_seconds
    ]
    for key in stale_keys:
        DISCOVERY_CACHE.pop(key, None)


class LemonadeDiscoveryProtocol(asyncio.DatagramProtocol):
    def __init__(self, ttl_seconds: int):
        super().__init__()
        self.ttl_seconds = ttl_seconds

    def datagram_received(self, data, addr):
        sender_ip, _ = addr
        if not _is_private_ipv4(sender_ip):
            return

        try:
            payload = json.loads(data.decode("utf-8"))
        except Exception:
            return

        if payload.get("service") != "lemonade":
            return

        hostname = payload.get("hostname") or sender_ip
        payload_url = payload.get("url", "")
        canonical_url = _build_canonical_url(sender_ip, payload_url)

        DISCOVERY_CACHE[sender_ip] = {
            "service": "lemonade",
            "hostname": hostname,
            "ip": sender_ip,
            "url": canonical_url,
            "raw_url": payload_url,
            "last_seen": time.time(),
        }


async def start_lemonade_discovery(app):
    if not app.state.config.ENABLE_LEMONADE_DISCOVERY:
        return

    port = app.state.config.LEMONADE_DISCOVERY_PORT
    ttl = app.state.config.LEMONADE_DISCOVERY_TTL_SECONDS

    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: LemonadeDiscoveryProtocol(ttl),
        local_addr=("0.0.0.0", port),
    )

    app.state.lemonade_discovery_transport = transport


def stop_lemonade_discovery(app):
    transport = getattr(app.state, "lemonade_discovery_transport", None)
    if transport:
        transport.close()
        app.state.lemonade_discovery_transport = None


##########################################
#
# API routes
#
##########################################

router = APIRouter()


@router.get("/config")
async def get_config(request: Request, user=Depends(get_admin_user)):
    return {
        "ENABLE_LEMONADE_API": request.app.state.config.ENABLE_LEMONADE_API,
        "LEMONADE_API_BASE_URLS": request.app.state.config.LEMONADE_API_BASE_URLS,
        "LEMONADE_API_KEYS": request.app.state.config.LEMONADE_API_KEYS,
        "LEMONADE_API_CONFIGS": request.app.state.config.LEMONADE_API_CONFIGS,
        "ENABLE_LEMONADE_DISCOVERY": request.app.state.config.ENABLE_LEMONADE_DISCOVERY,
        "LEMONADE_DISCOVERY_PORT": request.app.state.config.LEMONADE_DISCOVERY_PORT,
        "LEMONADE_DISCOVERY_TTL_SECONDS": request.app.state.config.LEMONADE_DISCOVERY_TTL_SECONDS,
    }


class LemonadeConfigForm(BaseModel):
    ENABLE_LEMONADE_API: Optional[bool] = None
    LEMONADE_API_BASE_URLS: list[str]
    LEMONADE_API_KEYS: list[str]
    LEMONADE_API_CONFIGS: dict
    ENABLE_LEMONADE_DISCOVERY: Optional[bool] = None
    LEMONADE_DISCOVERY_PORT: Optional[int] = None
    LEMONADE_DISCOVERY_TTL_SECONDS: Optional[int] = None


@router.post("/config/update")
async def update_config(
    request: Request, form_data: LemonadeConfigForm, user=Depends(get_admin_user)
):
    request.app.state.config.ENABLE_LEMONADE_API = form_data.ENABLE_LEMONADE_API
    request.app.state.config.LEMONADE_API_BASE_URLS = form_data.LEMONADE_API_BASE_URLS
    request.app.state.config.LEMONADE_API_KEYS = form_data.LEMONADE_API_KEYS

    # Check if API KEYS length is same than API URLS length
    if len(request.app.state.config.LEMONADE_API_KEYS) != len(
        request.app.state.config.LEMONADE_API_BASE_URLS
    ):
        if len(request.app.state.config.LEMONADE_API_KEYS) > len(
            request.app.state.config.LEMONADE_API_BASE_URLS
        ):
            request.app.state.config.LEMONADE_API_KEYS = (
                request.app.state.config.LEMONADE_API_KEYS[
                    : len(request.app.state.config.LEMONADE_API_BASE_URLS)
                ]
            )
        else:
            request.app.state.config.LEMONADE_API_KEYS += [""] * (
                len(request.app.state.config.LEMONADE_API_BASE_URLS)
                - len(request.app.state.config.LEMONADE_API_KEYS)
            )

    request.app.state.config.LEMONADE_API_CONFIGS = form_data.LEMONADE_API_CONFIGS

    if form_data.ENABLE_LEMONADE_DISCOVERY is not None:
        request.app.state.config.ENABLE_LEMONADE_DISCOVERY = (
            form_data.ENABLE_LEMONADE_DISCOVERY
        )
        if request.app.state.config.ENABLE_LEMONADE_DISCOVERY:
            await start_lemonade_discovery(request.app)
        else:
            stop_lemonade_discovery(request.app)

    if form_data.LEMONADE_DISCOVERY_PORT is not None:
        request.app.state.config.LEMONADE_DISCOVERY_PORT = (
            form_data.LEMONADE_DISCOVERY_PORT
        )

    if form_data.LEMONADE_DISCOVERY_TTL_SECONDS is not None:
        request.app.state.config.LEMONADE_DISCOVERY_TTL_SECONDS = (
            form_data.LEMONADE_DISCOVERY_TTL_SECONDS
        )

    # Remove the API configs that are not in the API URLS
    keys = list(map(str, range(len(request.app.state.config.LEMONADE_API_BASE_URLS))))
    request.app.state.config.LEMONADE_API_CONFIGS = {
        key: value
        for key, value in request.app.state.config.LEMONADE_API_CONFIGS.items()
        if key in keys
    }

    return {
        "ENABLE_LEMONADE_API": request.app.state.config.ENABLE_LEMONADE_API,
        "LEMONADE_API_BASE_URLS": request.app.state.config.LEMONADE_API_BASE_URLS,
        "LEMONADE_API_KEYS": request.app.state.config.LEMONADE_API_KEYS,
        "LEMONADE_API_CONFIGS": request.app.state.config.LEMONADE_API_CONFIGS,
        "ENABLE_LEMONADE_DISCOVERY": request.app.state.config.ENABLE_LEMONADE_DISCOVERY,
        "LEMONADE_DISCOVERY_PORT": request.app.state.config.LEMONADE_DISCOVERY_PORT,
        "LEMONADE_DISCOVERY_TTL_SECONDS": request.app.state.config.LEMONADE_DISCOVERY_TTL_SECONDS,
    }


class ConnectionVerificationForm(BaseModel):
    url: str
    key: Optional[str] = ""
    config: Optional[dict] = None


@router.post("/verify")
async def verify_connection(
    request: Request,
    form_data: ConnectionVerificationForm,
    user=Depends(get_admin_user),
):
    url = form_data.url
    key = form_data.key
    api_config = form_data.config or {}

    async with aiohttp.ClientSession(
        trust_env=True,
        timeout=aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_MODEL_LIST),
    ) as session:
        try:
            headers, cookies = await get_headers_and_cookies(
                request, url, key, api_config, user=user
            )

            async with session.get(
                f"{url}/models",
                headers=headers,
                cookies=cookies,
                ssl=AIOHTTP_CLIENT_SESSION_SSL,
            ) as r:
                try:
                    response_data = await r.json()
                except Exception:
                    response_data = await r.text()

                if r.status != 200:
                    if isinstance(response_data, (dict, list)):
                        return JSONResponse(status_code=r.status, content=response_data)
                    else:
                        return PlainTextResponse(status_code=r.status, content=response_data)

                return response_data

        except aiohttp.ClientError as e:
            log.exception(f"Client error: {str(e)}")
            raise HTTPException(
                status_code=500, detail="Open WebUI: Server Connection Error"
            )
        except Exception as e:
            log.exception(f"Unexpected error: {e}")
            raise HTTPException(
                status_code=500, detail="Open WebUI: Server Connection Error"
            )


@router.get("/discovery")
async def get_discovery(request: Request, user=Depends(get_admin_user)):
    ttl = request.app.state.config.LEMONADE_DISCOVERY_TTL_SECONDS
    _prune_discovery(ttl)
    entries = list(DISCOVERY_CACHE.values())
    entries.sort(key=lambda item: item.get("last_seen", 0), reverse=True)
    return {"data": entries}


@router.post("/discovery/refresh")
async def refresh_discovery(request: Request, user=Depends(get_admin_user)):
    ttl = request.app.state.config.LEMONADE_DISCOVERY_TTL_SECONDS
    _prune_discovery(ttl)
    entries = list(DISCOVERY_CACHE.values())
    entries.sort(key=lambda item: item.get("last_seen", 0), reverse=True)
    return {"data": entries}


class DiscoveryAddForm(BaseModel):
    url: str
    key: Optional[str] = ""
    config: Optional[dict] = None


@router.post("/discovery/add")
async def add_discovered_connection(
    request: Request, form_data: DiscoveryAddForm, user=Depends(get_admin_user)
):
    url = form_data.url.rstrip("/")
    key = form_data.key or ""
    config = form_data.config or {}

    request.app.state.config.LEMONADE_API_BASE_URLS = (
        request.app.state.config.LEMONADE_API_BASE_URLS + [url]
    )
    request.app.state.config.LEMONADE_API_KEYS = (
        request.app.state.config.LEMONADE_API_KEYS + [key]
    )

    request.app.state.config.LEMONADE_API_CONFIGS[
        len(request.app.state.config.LEMONADE_API_BASE_URLS) - 1
    ] = config

    return {
        "LEMONADE_API_BASE_URLS": request.app.state.config.LEMONADE_API_BASE_URLS,
        "LEMONADE_API_KEYS": request.app.state.config.LEMONADE_API_KEYS,
        "LEMONADE_API_CONFIGS": request.app.state.config.LEMONADE_API_CONFIGS,
    }


async def get_all_models_responses(request: Request, user: UserModel) -> list:
    if not request.app.state.config.ENABLE_LEMONADE_API:
        return []

    num_urls = len(request.app.state.config.LEMONADE_API_BASE_URLS)
    num_keys = len(request.app.state.config.LEMONADE_API_KEYS)

    if num_keys != num_urls:
        if num_keys > num_urls:
            request.app.state.config.LEMONADE_API_KEYS = (
                request.app.state.config.LEMONADE_API_KEYS[:num_urls]
            )
        else:
            request.app.state.config.LEMONADE_API_KEYS += [""] * (num_urls - num_keys)

    request_tasks = []
    for idx, url in enumerate(request.app.state.config.LEMONADE_API_BASE_URLS):
        api_config = request.app.state.config.LEMONADE_API_CONFIGS.get(
            str(idx),
            request.app.state.config.LEMONADE_API_CONFIGS.get(url, {}),  # Legacy support
        )

        enable = api_config.get("enable", True)
        model_ids = api_config.get("model_ids", [])

        if enable:
            if len(model_ids) == 0:
                request_tasks.append(
                    send_get_request(
                        request,
                        f"{url}/models",
                        request.app.state.config.LEMONADE_API_KEYS[idx],
                        user=user,
                        config=api_config,
                    )
                )
            else:
                model_list = {
                    "object": "list",
                    "data": [
                        {
                            "id": model_id,
                            "name": model_id,
                            "owned_by": "lemonade",
                            "lemonade": {"id": model_id},
                            "urlIdx": idx,
                        }
                        for model_id in model_ids
                    ],
                }
                request_tasks.append(
                    asyncio.ensure_future(asyncio.sleep(0, model_list))
                )
        else:
            request_tasks.append(asyncio.ensure_future(asyncio.sleep(0, None)))

    responses = await asyncio.gather(*request_tasks)

    for idx, response in enumerate(responses):
        if response:
            url = request.app.state.config.LEMONADE_API_BASE_URLS[idx]
            api_config = request.app.state.config.LEMONADE_API_CONFIGS.get(
                str(idx),
                request.app.state.config.LEMONADE_API_CONFIGS.get(url, {}),
            )

            connection_type = api_config.get("connection_type", "lemonade")
            prefix_id = api_config.get("prefix_id", None)
            tags = api_config.get("tags", [])

            model_list = (
                response if isinstance(response, list) else response.get("data", [])
            )
            if not isinstance(model_list, list):
                model_list = []

            for model in model_list:
                if "name" in model and model["name"] is None:
                    del model["name"]

                if prefix_id:
                    model["id"] = f"{prefix_id}.{model.get('id', model.get('name', ''))}"

                if tags:
                    model["tags"] = tags

                if connection_type:
                    model["connection_type"] = connection_type

    return responses


@cached(
    ttl=MODELS_CACHE_TTL,
    key=lambda _, user: f"lemonade_all_models_{user.id}" if user else "lemonade_all_models",
)
async def get_all_models(request: Request, user: UserModel) -> dict[str, list]:
    log.info("lemonade:get_all_models()")

    if not request.app.state.config.ENABLE_LEMONADE_API:
        return {"data": []}

    responses = await get_all_models_responses(request, user=user)

    def extract_data(response):
        if response and "data" in response:
            return response["data"]
        if isinstance(response, list):
            return response
        return None

    def get_merged_models(model_lists):
        models = {}

        for idx, model_list in enumerate(model_lists):
            if model_list is not None and "error" not in model_list:
                for model in model_list:
                    model_id = model.get("id") or model.get("name")
                    if model_id and model_id not in models:
                        models[model_id] = {
                            **model,
                            "name": model.get("name", model_id),
                            "owned_by": "lemonade",
                            "lemonade": model,
                            "connection_type": model.get("connection_type", "lemonade"),
                            "urlIdx": idx,
                        }

        return models

    models = get_merged_models(map(extract_data, responses))

    request.app.state.LEMONADE_MODELS = models
    return {"data": list(models.values())}


@router.get("/models")
@router.get("/models/{url_idx}")
async def get_models(
    request: Request, url_idx: Optional[int] = None, user=Depends(get_verified_user)
):
    models = {"data": []}

    if url_idx is None:
        models = await get_all_models(request, user=user)
    else:
        url = request.app.state.config.LEMONADE_API_BASE_URLS[url_idx]
        key = request.app.state.config.LEMONADE_API_KEYS[url_idx]

        api_config = request.app.state.config.LEMONADE_API_CONFIGS.get(
            str(url_idx),
            request.app.state.config.LEMONADE_API_CONFIGS.get(url, {}),
        )

        async with aiohttp.ClientSession(
            trust_env=True,
            timeout=aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_MODEL_LIST),
        ) as session:
            try:
                headers, cookies = await get_headers_and_cookies(
                    request, url, key, api_config, user=user
                )

                async with session.get(
                    f"{url}/models",
                    headers=headers,
                    cookies=cookies,
                    ssl=AIOHTTP_CLIENT_SESSION_SSL,
                ) as r:
                    if r.status != 200:
                        res = await r.json()
                        detail = f"External Error: {res.get('error', r.status)}"
                        raise Exception(detail)

                    response_data = await r.json()
                    models = response_data
            except aiohttp.ClientError as e:
                log.exception(f"Client error: {str(e)}")
                raise HTTPException(
                    status_code=500, detail="Open WebUI: Server Connection Error"
                )
            except Exception as e:
                log.exception(f"Unexpected error: {e}")
                raise HTTPException(
                    status_code=500, detail="Open WebUI: Server Connection Error"
                )

    if user.role == "user" and not BYPASS_MODEL_ACCESS_CONTROL:
        models["data"] = await get_filtered_models(models, user)

    return models


async def get_filtered_models(models, user, db=None):
    filtered_models = []
    for model in models.get("data", []):
        model_info = Models.get_model_by_id(model["id"], db=db)
        if model_info:
            if user.id == model_info.user_id or has_access(
                user.id, type="read", access_control=model_info.access_control, db=db
            ):
                filtered_models.append(model)
    return filtered_models


@router.post("/chat/completions")
async def generate_chat_completion(
    request: Request,
    form_data: dict,
    user=Depends(get_verified_user),
    bypass_filter: Optional[bool] = False,
    bypass_system_prompt: bool = False,
    db: Session = Depends(get_session),
):
    if BYPASS_MODEL_ACCESS_CONTROL:
        bypass_filter = True

    idx = 0
    payload = {**form_data}
    metadata = payload.pop("metadata", None)

    model_id = form_data.get("model")
    model_info = Models.get_model_by_id(model_id, db=db)

    if model_info:
        if model_info.base_model_id:
            base_model_id = (
                request.base_model_id
                if hasattr(request, "base_model_id")
                else model_info.base_model_id
            )
            payload["model"] = base_model_id
            model_id = base_model_id

        params = model_info.params.model_dump()

        if params:
            system = params.pop("system", None)
            payload = apply_model_params_to_body_openai(params, payload)
            if not bypass_system_prompt:
                payload = apply_system_prompt_to_body(system, payload, metadata, user)

        if not bypass_filter and user.role == "user":
            if not (
                user.id == model_info.user_id
                or has_access(
                    user.id,
                    type="read",
                    access_control=model_info.access_control,
                    db=db,
                )
            ):
                raise HTTPException(status_code=403, detail="Model not found")
    elif not bypass_filter and user.role != "admin":
        raise HTTPException(status_code=403, detail="Model not found")

    await get_all_models(request, user=user)
    model = request.app.state.LEMONADE_MODELS.get(model_id)
    if model:
        idx = model["urlIdx"]
    else:
        raise HTTPException(status_code=404, detail="Model not found")

    api_config = request.app.state.config.LEMONADE_API_CONFIGS.get(
        str(idx),
        request.app.state.config.LEMONADE_API_CONFIGS.get(
            request.app.state.config.LEMONADE_API_BASE_URLS[idx], {}
        ),
    )

    prefix_id = api_config.get("prefix_id", None)
    if prefix_id:
        payload["model"] = payload["model"].replace(f"{prefix_id}.", "")

    url = request.app.state.config.LEMONADE_API_BASE_URLS[idx]
    key = request.app.state.config.LEMONADE_API_KEYS[idx]

    if "max_tokens" in payload and "max_completion_tokens" in payload:
        del payload["max_tokens"]

    if "logit_bias" in payload and payload["logit_bias"]:
        logit_bias = convert_logit_bias_input_to_json(payload["logit_bias"])
        if logit_bias:
            payload["logit_bias"] = json.loads(logit_bias)

    headers, cookies = await get_headers_and_cookies(
        request, url, key, api_config, metadata, user=user
    )

    payload = json.dumps(payload)

    r = None
    session = None
    streaming = False

    try:
        session = aiohttp.ClientSession(
            trust_env=True, timeout=aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT)
        )

        r = await session.request(
            method="POST",
            url=f"{url}/chat/completions",
            data=payload,
            headers=headers,
            cookies=cookies,
            ssl=AIOHTTP_CLIENT_SESSION_SSL,
        )

        if "text/event-stream" in r.headers.get("Content-Type", ""):
            streaming = True
            return StreamingResponse(
                stream_chunks_handler(r.content),
                status_code=r.status,
                headers=dict(r.headers),
                background=BackgroundTask(
                    cleanup_response, response=r, session=session
                ),
            )
        else:
            try:
                response = await r.json()
            except Exception:
                response = await r.text()

            if r.status >= 400:
                if isinstance(response, (dict, list)):
                    return JSONResponse(status_code=r.status, content=response)
                else:
                    return PlainTextResponse(status_code=r.status, content=response)

            return response
    except Exception as e:
        log.exception(e)
        raise HTTPException(
            status_code=r.status if r else 500,
            detail="Open WebUI: Server Connection Error",
        )
    finally:
        if not streaming:
            await cleanup_response(r, session)


@router.post("/embeddings")
async def embeddings(request: Request, form_data: dict, user=Depends(get_verified_user)):
    idx = 0
    body = json.dumps(form_data)

    await get_all_models(request, user=user)
    model_id = form_data.get("model")
    models = request.app.state.LEMONADE_MODELS
    if model_id in models:
        idx = models[model_id]["urlIdx"]

    url = request.app.state.config.LEMONADE_API_BASE_URLS[idx]
    key = request.app.state.config.LEMONADE_API_KEYS[idx]
    api_config = request.app.state.config.LEMONADE_API_CONFIGS.get(
        str(idx),
        request.app.state.config.LEMONADE_API_CONFIGS.get(url, {}),
    )

    r = None
    session = None
    streaming = False

    headers, cookies = await get_headers_and_cookies(
        request, url, key, api_config, user=user
    )
    try:
        session = aiohttp.ClientSession(trust_env=True)
        r = await session.request(
            method="POST",
            url=f"{url}/embeddings",
            data=body,
            headers=headers,
            cookies=cookies,
        )

        if "text/event-stream" in r.headers.get("Content-Type", ""):
            streaming = True
            return StreamingResponse(
                r.content,
                status_code=r.status,
                headers=dict(r.headers),
                background=BackgroundTask(cleanup_response, response=r, session=session),
            )
        else:
            try:
                response_data = await r.json()
            except Exception:
                response_data = await r.text()

            if r.status >= 400:
                if isinstance(response_data, (dict, list)):
                    return JSONResponse(status_code=r.status, content=response_data)
                else:
                    return PlainTextResponse(
                        status_code=r.status, content=response_data
                    )

            return response_data
    except Exception as e:
        log.exception(e)
        raise HTTPException(
            status_code=r.status if r else 500,
            detail="Open WebUI: Server Connection Error",
        )
    finally:
        if not streaming:
            await cleanup_response(r, session)
