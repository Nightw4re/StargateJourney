package net.povstalec.sgjourney.common.sgjourney;

/** Platform-independent decisions for Ma'Tok item use. */
public final class StaffWeaponRules
{
	public static final int PASS = 0;
	public static final int RELOAD = 1;
	public static final int TOGGLE = 2;
	public static final int SHOOT = 3;

	public static int useAction(boolean sneaking, boolean offHandStaff, boolean mainHandStaff, boolean open)
	{
		if(sneaking)
		{
			if(offHandStaff)
				return RELOAD;
			if(mainHandStaff)
				return TOGGLE;
			return PASS;
		}
		if(open)
			return SHOOT;
		return PASS;
	}

	public static boolean canAttackBlock(boolean creative)
	{
		return !creative;
	}

	public static int fuelToDrain(int available, int cost)
	{
		if(available < cost)
			return available;
		return cost;
	}
}
