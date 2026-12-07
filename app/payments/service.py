# app/payments/service.py
import logging
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import PaymentInitiationError
from app.payments.daraja import DarajaClient
from app.payments.models import PaymentStatus
from app.payments.repository import PaymentRepository
from app.reservations.models import ReservationStatus
from app.reservations.repository import ReservationRepository

logger = logging.getLogger(__name__)


class PaymentService:
    def __init__(self):
        self.daraja = DarajaClient()

    async def initiate_stk_payment(
        self,
        db: AsyncSession,
        phone_number: str,
        amount: int,
        account_reference: str,
        transaction_desc: str,
    ):
       

        response = await self.daraja.send_stk_push(
            phone_number=phone_number,
            amount=amount,
            account_reference=account_reference,
            transaction_desc=transaction_desc,
        )

        print("1. DARAJA RESPONSE:", response)

        # ResponseCode == 0 only means Safaricom accepted
        # the STK request for processing.
        if response.get("ResponseCode") != "0":
            print("2. STK REJECTED")
            return {
                "success": False,
                "message": "STK Push request was rejected",
                "data": response,
            }
        print("3. STK ACCEPTED")

        repository = PaymentRepository(db)
        print("4. REPOSITORY CREATED")

        payment = await repository.create_payment(
           phone_number=phone_number,
           amount=amount,
           account_reference=account_reference,
           merchant_request_id=response["MerchantRequestID"],
           checkout_request_id=response["CheckoutRequestID"],
        )

        print("5. PAYMENT CREATED:", payment)
        print("6. PAYMENT ID:", payment.id)

        return {
            "success": True,
            "message": "STK Push sent successfully",
            "checkout_request_id": response.get("CheckoutRequestID"),
            "merchant_request_id": response.get("MerchantRequestID"),
        }

    async def query_stk_status(self, checkout_request_id: str):
      

        response = await self.daraja.stk_query(
            checkout_request_id=checkout_request_id
        )

        result_code = response.get("ResultCode")

        if result_code == "0":
            status = "SUCCESS"
        elif result_code == "1032":
            status = "CANCELLED"
        elif result_code == "1037":
            status = "TIMEOUT"
        elif result_code == "1":
            status = "INSUFFICIENT_FUNDS"
        else:
            status = "FAILED"

        return {
            "status": status,
            "result_code": result_code,
            "result_description": response.get("ResultDesc"),
            "checkout_request_id": checkout_request_id,
        }

    async def initiate_reservation_payment(
        self,
        db: AsyncSession,
        reservation_id,
        phone_number: str,
        amount: int,
        account_reference: str,
        transaction_desc: str,
    ) -> str:
        """STK push for a reservation. The amount comes from the server-side quote, never the client.

        Returns the CheckoutRequestID. Raises PaymentInitiationError if Daraja
        rejects the request or cannot be reached.
        """
        repository = PaymentRepository(db)
        payment = await repository.create_pending(
            phone_number=phone_number,
            amount=amount,
            account_reference=account_reference,
            reservation_id=reservation_id,
        )

        try:
            response = await self.daraja.send_stk_push(
                phone_number=phone_number,
                amount=amount,
                account_reference=account_reference,
                transaction_desc=transaction_desc,
            )
        except Exception as exc:  # network error, bad token, timeout...
            logger.exception("STK push call failed")
            await repository.mark_failed(payment, f"STK request error: {exc}")
            raise PaymentInitiationError("Could not reach M-Pesa, please try again")

        # ResponseCode "0" only means Safaricom accepted the request, NOT that money moved.
        if response.get("ResponseCode") != "0":
            await repository.mark_failed(payment, f"STK rejected: {response}")
            raise PaymentInitiationError("M-Pesa rejected the payment request")

        await repository.attach_checkout_ids(
            payment,
            merchant_request_id=response["MerchantRequestID"],
            checkout_request_id=response["CheckoutRequestID"],
        )
        return response["CheckoutRequestID"]

    async def process_callback(self, payload: dict, db: AsyncSession):
        """Handle Daraja's async result. Safe to receive twice (idempotent)."""
        callback = payload["Body"]["stkCallback"]
        checkout_request_id = callback["CheckoutRequestID"]
        merchant_request_id = callback.get("MerchantRequestID")
        result_code = int(callback["ResultCode"])
        result_description = callback.get("ResultDesc", "")

        # Failed callbacks carry no CallbackMetadata, so never assume it exists.
        items = (callback.get("CallbackMetadata") or {}).get("Item", [])
        metadata = {item["Name"]: item.get("Value") for item in items}
        receipt_number = metadata.get("MpesaReceiptNumber")

        payments = PaymentRepository(db)
        reservations = ReservationRepository(db)

        payment = await payments.get_by_checkout_request_id(checkout_request_id, lock=True)
        if payment is None:
            await db.rollback()
            logger.warning("Callback for unknown CheckoutRequestID %s", checkout_request_id)
            return {"status": "UNKNOWN_PAYMENT", "checkout_request_id": checkout_request_id}

        if payment.status != PaymentStatus.PENDING:
            current_status = payment.status  # read BEFORE rollback expires the object
            await db.rollback()  # release the row lock
            logger.info("Duplicate callback for %s ignored (already %s)", checkout_request_id, current_status)
            return {"status": "DUPLICATE", "payment_status": current_status,
                    "checkout_request_id": checkout_request_id}

        paid = result_code == 0
        note = result_description
        if paid:
            paid_amount = Decimal(str(metadata.get("Amount", "0")))
            if paid_amount != Decimal(payment.amount):
                paid = False
                note = f"AMOUNT_MISMATCH: paid {paid_amount}, expected {payment.amount}. Needs manual review."

        await payments.update_payment_result(
            payment=payment,
            status=PaymentStatus.SUCCESS if paid else PaymentStatus.FAILED,
            result_code=result_code,
            result_description=note,
            receipt_number=receipt_number,
        )

        reservation_status = None
        if payment.reservation_id is not None:
            target = ReservationStatus.CONFIRMED if paid else ReservationStatus.FAILED
            applied = await reservations.mark_if_pending(payment.reservation_id, target)
            reservation_status = target if applied else "UNCHANGED"
            if paid and not applied:
                # Money arrived but the hold had already expired/cancelled: flag for a refund.
                payment.result_description = (
                    f"{note} | LATE_PAYMENT: reservation was no longer pending, refund required"
                )
                logger.error("LATE PAYMENT %s for reservation %s", receipt_number, payment.reservation_id)

        await db.commit()  # payment + reservation change together

        return {
            "status": "SUCCESS" if paid else "FAILED",
            "checkout_request_id": checkout_request_id,
            "merchant_request_id": merchant_request_id,
            "result_code": result_code,
            "result_description": note,
            "reservation_status": reservation_status,
            "amount": metadata.get("Amount"),
            "mpesa_receipt_number": receipt_number,
            "transaction_date": metadata.get("TransactionDate"),
            "phone_number": metadata.get("PhoneNumber"),
        }

payment_service = PaymentService()
