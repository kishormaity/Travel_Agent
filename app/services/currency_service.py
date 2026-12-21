from app.core.provider_limits import check_response
from app.core import operations as ops
from app.schemas.pricing import positive
import httpx
from loguru import logger
from app.config import CURRENCY_API_BASE_URL


class CurrencyService:
    """
    Handles communication with the Frankfurter Currency API.
    """

    def __init__(self):
        self.base_url = CURRENCY_API_BASE_URL

    def convert_currency(
        self,
        amount: float,
        from_currency: str,
        to_currency: str,
    ) -> dict:
        """
        Convert an amount from one currency to another.

        Args:
            amount: Amount to convert.
            from_currency: Source currency code (e.g. USD).
            to_currency: Target currency code (e.g. INR).

        Returns:
            Dictionary containing conversion result.
        """

        supported = "AUD BRL CAD CHF CNY CZK DKK EUR GBP HKD HUF IDR ILS INR ISK JPY KRW MXN MYR NOK NZD PHP PLN RON SEK SGD THB TRY USD ZAR".split()
        from_currency = str(from_currency).strip().upper()
        to_currency = str(to_currency).strip().upper()
        if from_currency not in supported or to_currency not in supported:
            raise ValueError(
                "Unsupported currency code."
            )

        if positive(amount) is None:
            raise ValueError(
                "Amount must be greater than zero."
            )

        if from_currency == to_currency:
            return dict(amount=amount, from_currency=from_currency, to_currency=to_currency,
                        converted_amount=amount, exchange_rate=1.0, provider=None,
                        rate_type="identity", date=None)

        endpoint = f"{self.base_url}/latest"

        params = {
            "amount": amount,
            "from": from_currency.upper(),
            "to": to_currency.upper(),
        }

        try:

            with httpx.Client(
                timeout=ops.remaining(10.0),
                follow_redirects=False,
            ) as client:

                ops.travel_attempt("currency")
                response = client.get(
                    endpoint,
                    params=params,
                )

                check_response(response, "currency")
                response.raise_for_status()

                data = response.json()

                from app.schemas.api.response_models import CurrencyResponseModel
                validated = CurrencyResponseModel.model_validate(data)

                if validated.rates is None or to_currency.upper() not in validated.rates:
                    raise ValueError(
                        f"Invalid currency code: {to_currency.upper()}"
                    )

                converted_amount = validated.rates[to_currency.upper()]

                if (validated.amount != amount or validated.base != from_currency
                        or not positive(converted_amount) or not positive(converted_amount / amount)):
                    raise ValueError("Invalid reference conversion")
                logger.info(
                    f"Currency converted successfully: "
                    f"{amount} {from_currency.upper()} -> "
                    f"{converted_amount} {to_currency.upper()}"
                )

                return {
                    "amount": amount, "rate_type": "daily_reference", "provider": "Frankfurter",
                    "from_currency": validated.base,
                    "to_currency": to_currency.upper(),
                    "converted_amount": converted_amount,
                    "exchange_rate": converted_amount / amount,
                    "date": validated.date,
                }

        except httpx.HTTPStatusError as error:

            logger.error(
                f"Currency API Error: {error.response.text}"
            )

            raise Exception(
                f"Failed to convert {amount} {from_currency.upper()} to "
                f"{to_currency.upper()} (HTTP {error.response.status_code})."
            ) from error

        except httpx.RequestError as error:

            logger.error(
                f"Unable to connect to Frankfurter API: {error}"
            )

            raise Exception(
                "Unable to connect to Currency API."
            ) from error

        except Exception as error:

            logger.exception(
                f"Unexpected error while converting currency: {error}"
            )

            raise
