from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.payments.models import Payment, PaymentStatus


class PaymentRepository:

    def __init__(self, db: AsyncSession):
        self.db = db



    async def create_payment(
    self,
    phone_number: str,
    amount: int,
    account_reference: str,
    merchant_request_id: str,
    checkout_request_id: str,
):
     print("REPOSITORY: create_payment called")
     payment = Payment(
        phone_number=phone_number,
        amount=amount,
        account_reference=account_reference,
        merchant_request_id=merchant_request_id,
        checkout_request_id=checkout_request_id,
        status="PENDING",
    )
     print("REPOSITORY: payment object created")

     self.db.add(payment)
     print("REPOSITORY: added to session")

     await self.db.commit()
     print("REPOSITORY: COMMIT SUCCESSFUL")

     await self.db.refresh(payment)
     print("REPOSITORY: REFRESH SUCCESSFUL")
    

     return payment

    


    async def get_by_checkout_request_id(
    self,
    checkout_request_id: str,
    lock: bool = False,
):
     statement = select(Payment).where(
        Payment.checkout_request_id == checkout_request_id
    )
     if lock:
        # SELECT ... FOR UPDATE: two simultaneous callbacks for the same
        # payment are processed one after the other, not at the same time.
        statement = statement.with_for_update()

     result = await self.db.execute(statement)

     return result.scalar_one_or_none()

    async def update_payment_result(
    self,
    payment: Payment,
    status: str,
    result_code: int,
    result_description: str,
    receipt_number: str | None = None,
):
     payment.status = status
     payment.result_code = result_code
     payment.result_description = result_description
     payment.mpesa_receipt_number = receipt_number

     # No commit here: the callback handler updates the payment AND the
     # reservation, then commits once so both change together or not at all.
     await self.db.flush()

     return payment

    async def create_pending(
        self,
        phone_number: str,
        amount: int,
        account_reference: str,
        reservation_id: UUID | None = None,
    ) -> Payment:
        """Local record first (PENDING); Daraja ids are attached once the STK push is accepted."""
        payment = Payment(
            phone_number=phone_number,
            amount=amount,
            account_reference=account_reference,
            reservation_id=reservation_id,
            status=PaymentStatus.PENDING,
        )
        self.db.add(payment)
        await self.db.commit()
        await self.db.refresh(payment)
        return payment

    async def attach_checkout_ids(
        self, payment: Payment, merchant_request_id: str, checkout_request_id: str
    ) -> Payment:
        payment.merchant_request_id = merchant_request_id
        payment.checkout_request_id = checkout_request_id
        await self.db.commit()
        await self.db.refresh(payment)
        return payment

    async def mark_failed(self, payment: Payment, description: str) -> Payment:
        payment.status = PaymentStatus.FAILED
        payment.result_description = description
        await self.db.commit()
        await self.db.refresh(payment)
        return payment
