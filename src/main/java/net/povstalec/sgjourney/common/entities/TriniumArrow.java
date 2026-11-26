package net.povstalec.sgjourney.common.entities;

import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.projectile.AbstractArrow;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.Level;
import net.minecraft.world.phys.BlockHitResult;
import net.povstalec.sgjourney.common.init.EntityInit;
import net.povstalec.sgjourney.common.init.ItemInit;
import net.povstalec.sgjourney.common.init.TagInit;
import net.povstalec.sgjourney.common.sgjourney.TriniumArrowRules;
import org.jetbrains.annotations.NotNull;

import javax.annotation.Nullable;

public class TriniumArrow extends AbstractArrow
{
	public static final double MIN_BREAK_SPEED = TriniumArrowRules.MIN_BREAK_SPEED; // Minimum speed needed to break blocks
	public static final double MIN_BREAK_SPEED_SQR = TriniumArrowRules.MIN_BREAK_SPEED_SQR;
	
	public TriniumArrow(EntityType<? extends AbstractArrow> type, Level level)
	{
		super(type, level);
	}
	
	public TriniumArrow(Level level, LivingEntity owner, ItemStack pickupItemStack, @Nullable ItemStack firedFromWeapon)
	{
		super(EntityInit.TRINIUM_ARROW.get(), owner, level, pickupItemStack, firedFromWeapon);
	}
	
	@Override
	protected @NotNull ItemStack getDefaultPickupItem()
	{
		return new ItemStack(ItemInit.TRINIUM_ARROW.get());
	}
	
	@Override
	protected void onHitBlock(BlockHitResult blockHitResult)
	{
		if(TriniumArrowRules.breaksBlock(this.level().getBlockState(blockHitResult.getBlockPos()).is(TagInit.Blocks.TRINIUM_ARROW_CAN_BREAK), this.getDeltaMovement().lengthSqr()))
			this.level().destroyBlock(blockHitResult.getBlockPos(), true);
		else
			super.onHitBlock(blockHitResult);
	}
}
