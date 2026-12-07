from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional

import stripe

from .config import get_settings
from .firebase_store import get_store
from .models import PlanTier, UserProfile

logger = logging.getLogger(__name__)


def get_plan_catalog() -> List[PlanTier]:
    s = get_settings()
    return [
        PlanTier(
            id="starter",
            name="Evangelist",
            price_usd_monthly=9,
            monthly_credits=120,
            stripe_price_id=s.stripe_price_starter,
            approx_sermon_hours="~2 hrs standard / 4 hrs economy",
            popular=False,
            features={
                "en": [
                    "120 credits every month (up to 2 hrs of sermons)",
                    "Kinyarwanda, French & English subtitles (FR/EN never dubbed)",
                    "Dual YouTube-ready .SRT exports + MP4 download",
                    "Ijambo Auto-Dub English voice for Kinyarwanda speech",
                    "Direct YouTube upload + 24-hour download window",
                ],
                "rw": [
                    "Amanota 120 buri kwezi (amasaha ~2 y'inyigisho)",
                    "Inyandiko z'Ikinyarwanda, Igifaransa n'Icyongereza (FR/EN ntizihindurwa ijwi)",
                    "Amadosiye 2 ya YouTube .SRT + gukuramo videwo MP4",
                    "Ijambo Auto-Dub ihindura Ikinyarwanda gusa mu Cyongereza",
                    "Kohereza kuri YouTube ako kanya + amasaha 24 yo gukuramo videwo",
                ],
                "fr": [
                    "120 crédits par mois (~2 h de prédications)",
                    "Sous-titres Kinyarwanda, Français & Anglais (FR/EN jamais doublés)",
                    "2 fichiers YouTube .SRT + téléchargement vidéo MP4",
                    "Ijambo Auto-Dub en anglais sur le Kinyarwanda uniquement",
                    "Publication directe YouTube + téléchargement pendant 24 h",
                ],
            },
        ),
        PlanTier(
            id="ministry",
            name="Ministry",
            price_usd_monthly=29,
            monthly_credits=450,
            stripe_price_id=s.stripe_price_ministry,
            approx_sermon_hours="~7.5 hrs standard / 15 hrs economy",
            popular=True,
            features={
                "en": [
                    "450 credits every month (every Sunday + midweek service)",
                    "Everything in Evangelist + priority fast processing",
                    "Custom church & pastor biblical glossary",
                    "All 5 Ijambo Auto-Dub English voices",
                    "Direct YouTube publish (with or without Auto-Dub + .SRT)",
                ],
                "rw": [
                    "Amanota 450 buri kwezi (amateraniro ya buri cyumweru yose)",
                    "Ibiri muri Evangelist byose + kwihutisha",
                    "Inkoranyamagambo y'itorero n'amazina y'abapasiteri",
                    "Amajwi 5 yose ya Ijambo Auto-Dub mu Cyongereza",
                    "Kohereza kuri YouTube (hamwe na Auto-Dub cyangwa ijwi ry'umwimerere + .SRT)",
                ],
                "fr": [
                    "450 crédits par mois (chaque culte du dimanche + semaine)",
                    "Tout d'Evangelist + traitement rapide prioritaire",
                    "Glossaire biblique & noms de pasteurs personnalisés",
                    "Les 5 voix anglaises Ijambo Auto-Dub",
                    "Publication directe YouTube (avec ou sans Auto-Dub + .SRT)",
                ],
            },
        ),
        PlanTier(
            id="broadcast",
            name="Broadcast",
            price_usd_monthly=79,
            monthly_credits=1500,
            stripe_price_id=s.stripe_price_broadcast,
            approx_sermon_hours="~25 hrs standard / 50 hrs economy",
            popular=False,
            features={
                "en": [
                    "1,500 credits every month (conferences, TV & revivals)",
                    "Multi-campus & full-length sermon MP4 exports",
                    "Priority transcription + Ijambo Auto-Dub queue",
                    "Unlimited cue edits, re-translations & dub regenerations",
                    "Direct YouTube publishing + 24h auto-cleaned workspace",
                ],
                "rw": [
                    "Amanota 1,500 buri kwezi (ibiterane, TV n'amatorero manini)",
                    "Gukuramo amavidewo maremare ya MP4 n'inyandiko .SRT",
                    "Kwakirwa mbere mu guhindura no gukora Ijambo Auto-Dub",
                    "Guhindura no kuvugurura inyandiko nta mupaka",
                    "Kohereza kuri YouTube ako kanya + amasaha 24 yo kubika",
                ],
                "fr": [
                    "1 500 crédits par mois (conférences, TV & croisades)",
                    "Exports MP4 complets pour conférences et cultes longs",
                    "File prioritaire transcription + Ijambo Auto-Dub",
                    "Éditions, retraductions et régénérations illimitées",
                    "Publication directe YouTube + espace nettoyé après 24 h",
                ],
            },
        ),
    ]


def get_plan_by_id(plan_id: str) -> Optional[PlanTier]:
    for p in get_plan_catalog():
        if p.id == plan_id:
            return p
    return None


def get_plan_by_price_id(price_id: str) -> Optional[PlanTier]:
    for p in get_plan_catalog():
        if p.stripe_price_id and p.stripe_price_id == price_id:
            return p
    return None


def _configure_stripe() -> None:
    s = get_settings()
    if not s.stripe_secret_key:
        raise RuntimeError("STRIPE_SECRET_KEY is not configured.")
    stripe.api_key = s.stripe_secret_key


def create_checkout_session(
    user: UserProfile,
    plan_id: str,
    success_url: Optional[str] = None,
    cancel_url: Optional[str] = None,
) -> Dict[str, str]:
    _configure_stripe()
    plan = get_plan_by_id(plan_id)
    if not plan or not plan.stripe_price_id:
        raise ValueError(f"Plan '{plan_id}' is not configured with a Stripe Price ID.")

    settings = get_settings()
    store = get_store()

    customer_id = user.stripe_customer_id
    if not customer_id:
        customer = stripe.Customer.create(
            email=user.email,
            name=user.display_name or user.email,
            metadata={"firebase_uid": user.uid},
        )
        customer_id = customer.id
        user.stripe_customer_id = customer_id
        store.save_user(user)

    base_url = settings.public_frontend_url.rstrip("/")
    session = stripe.checkout.Session.create(
        customer=customer_id,
        mode="subscription",
        line_items=[{"price": plan.stripe_price_id, "quantity": 1}],
        allow_promotion_codes=True,
        client_reference_id=user.uid,
        metadata={
            "firebase_uid": user.uid,
            "plan_id": plan.id,
            "monthly_credits": str(plan.monthly_credits),
        },
        subscription_data={
            "metadata": {
                "firebase_uid": user.uid,
                "plan_id": plan.id,
                "monthly_credits": str(plan.monthly_credits),
            }
        },
        success_url=success_url or f"{base_url}/?checkout=success&plan={plan.id}",
        cancel_url=cancel_url or f"{base_url}/?checkout=canceled",
    )
    return {"checkout_url": session.url, "session_id": session.id}


def create_billing_portal_session(
    user: UserProfile, return_url: Optional[str] = None
) -> Dict[str, str]:
    _configure_stripe()
    if not user.stripe_customer_id:
        raise ValueError("No active Stripe billing account found for this user yet.")
    settings = get_settings()
    portal = stripe.billing_portal.Session.create(
        customer=user.stripe_customer_id,
        return_url=return_url or settings.public_frontend_url,
    )
    return {"portal_url": portal.url}


def handle_stripe_webhook(payload: bytes, sig_header: str) -> Dict[str, str]:
    _configure_stripe()
    settings = get_settings()
    store = get_store()

    if settings.stripe_webhook_secret:
        event_obj = stripe.Webhook.construct_event(
            payload, sig_header, settings.stripe_webhook_secret
        )
    else:
        import json

        event_obj = stripe.Event.construct_from(json.loads(payload.decode("utf-8")), stripe.api_key)

    event = event_obj.to_dict_recursive() if hasattr(event_obj, "to_dict_recursive") else dict(event_obj)
    event_id = event["id"]
    event_type = event["type"]

    if not store.mark_webhook_processed(event_id):
        return {"status": "already_processed", "event": event_type}

    obj = event["data"]["object"]

    if event_type == "checkout.session.completed":
        uid = obj.get("client_reference_id") or (obj.get("metadata") or {}).get("firebase_uid")
        customer_id = obj.get("customer")
        sub_id = obj.get("subscription")
        plan_id = (obj.get("metadata") or {}).get("plan_id")
        if uid:
            user = store.get_user(uid)
            if user:
                user.stripe_customer_id = customer_id or user.stripe_customer_id
                user.stripe_subscription_id = sub_id or user.stripe_subscription_id
                if plan_id:
                    plan = get_plan_by_id(plan_id)
                    if plan:
                        user.plan = plan.id
                        user.monthly_credit_allowance = plan.monthly_credits
                        user.subscription_status = "active"
                store.save_user(user)
        logger.info("Stripe checkout completed for uid=%s plan=%s", uid, plan_id)

    elif event_type == "invoice.paid":
        customer_id = obj.get("customer")
        sub_id = obj.get("subscription")
        lines = (obj.get("lines") or {}).get("data") or []
        price_id = ""
        period_end_ts = None
        if lines:
            price_obj = lines[0].get("price") or {}
            price_id = price_obj.get("id", "")
            period_end_ts = (lines[0].get("period") or {}).get("end")

        plan = get_plan_by_price_id(price_id)
        user = store.find_user_by_stripe_customer(customer_id)
        if not user and sub_id:
            try:
                sub_obj = stripe.Subscription.retrieve(sub_id)
                sub = sub_obj.to_dict_recursive() if hasattr(sub_obj, "to_dict_recursive") else dict(sub_obj)
                uid = (sub.get("metadata") or {}).get("firebase_uid")
                if uid:
                    user = store.get_user(uid)
                if not plan:
                    plan = get_plan_by_id((sub.get("metadata") or {}).get("plan_id", ""))
            except Exception as err:
                logger.warning("Failed retrieving subscription %s: %s", sub_id, err)

        if user and plan:
            user.plan = plan.id
            user.monthly_credit_allowance = plan.monthly_credits
            user.subscription_status = "active"
            user.stripe_subscription_id = sub_id or user.stripe_subscription_id
            if period_end_ts:
                user.current_period_end = datetime.fromtimestamp(
                    int(period_end_ts), tz=timezone.utc
                ).isoformat()
            store.save_user(user)
            store.adjust_credits(
                uid=user.uid,
                delta=plan.monthly_credits,
                reason="stripe_subscription_credit_grant",
                meta={
                    "plan_id": plan.id,
                    "invoice_id": obj.get("id"),
                    "amount_paid": obj.get("amount_paid"),
                },
            )
            logger.info(
                "Granted %d credits to uid=%s for plan=%s",
                plan.monthly_credits,
                user.uid,
                plan.id,
            )

    elif event_type in ("customer.subscription.updated", "customer.subscription.deleted"):
        customer_id = obj.get("customer")
        status_str = obj.get("status", "canceled")
        user = store.find_user_by_stripe_customer(customer_id)
        if user:
            user.subscription_status = status_str
            if event_type == "customer.subscription.deleted" or status_str in (
                "canceled",
                "unpaid",
            ):
                user.plan = "free"
                user.monthly_credit_allowance = get_settings().free_trial_credits
            else:
                items = (obj.get("items") or {}).get("data") or []
                if items:
                    price_id = (items[0].get("price") or {}).get("id", "")
                    plan = get_plan_by_price_id(price_id)
                    if plan:
                        user.plan = plan.id
                        user.monthly_credit_allowance = plan.monthly_credits
            period_end = obj.get("current_period_end")
            if period_end:
                user.current_period_end = datetime.fromtimestamp(
                    int(period_end), tz=timezone.utc
                ).isoformat()
            store.save_user(user)

    return {"status": "ok", "event": event_type}
