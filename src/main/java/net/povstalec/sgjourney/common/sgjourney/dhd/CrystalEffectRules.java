package net.povstalec.sgjourney.common.sgjourney.dhd;

/** Platform-independent decisions used to recalculate a DHD's crystal effects. */
public final class CrystalEffectRules
{
	public static final long UNLIMITED = -1L;

	public static boolean hasUnlimitedEnergyLimit(int regularCrystals, int advancedCrystals)
	{
		return regularCrystals >= 4 || advancedCrystals >= 3;
	}

	public static boolean contributesToCommunicationRange(boolean hasFrequency)
	{
		return !hasFrequency;
	}

	public static int autocloseTicks(boolean advancedProtocolsActive, int configuredTicks)
	{
		if(advancedProtocolsActive)
			return configuredTicks;
		return 0;
	}

	public static boolean shouldAutoclose(boolean hasTraveler, long elapsedTicks, int delayTicks)
	{
		return hasTraveler && delayTicks > 0 && elapsedTicks > delayTicks;
	}
}
