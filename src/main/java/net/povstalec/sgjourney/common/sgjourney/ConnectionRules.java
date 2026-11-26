package net.povstalec.sgjourney.common.sgjourney;

/** Connection decisions shared by the Java network and the Horizon adapter. */
public final class ConnectionRules
{
	public static final int CAN_CONNECT = 0;
	public static final int SELF_DIAL = 1;
	public static final int TARGET_BUSY = 2;

	public static final int SYSTEM_WIDE = 0;
	public static final int INTERSTELLAR = 1;
	public static final int INTERGALACTIC = 2;

	public static boolean searchesRegionalStructures(boolean mustBeLoaded, boolean hasStargates)
	{
		return !mustBeLoaded && !hasStargates;
	}

	public static int connectionType(boolean sameDimension, boolean sameRegion, boolean commonGalaxy)
	{
		if(sameDimension || sameRegion)
			return SYSTEM_WIDE;
		return commonGalaxy ? INTERSTELLAR : INTERGALACTIC;
	}

	public static int gatePairStatus(boolean sameGate, boolean targetConnected)
	{
		if(sameGate)
			return SELF_DIAL;
		if(targetConnected)
			return TARGET_BUSY;
		return CAN_CONNECT;
	}

	public static boolean isEstablished(long elapsedTicks, long openingTicks)
	{
		return elapsedTicks >= openingTicks;
	}

	public static boolean exceedsOpenTime(long openTicks, long maxOpenTicks)
	{
		return openTicks > maxOpenTicks;
	}

	public static int compareGatePreference(boolean preferDHD, boolean preferGeneration,
			boolean hasDHD, boolean otherHasDHD, int generation, int otherGeneration,
			int timesOpened, int otherTimesOpened)
	{
		if(preferDHD && hasDHD != otherHasDHD)
			return hasDHD ? -1 : 1;
		if(preferGeneration && generation != otherGeneration)
			return otherGeneration - generation;
		if(timesOpened > otherTimesOpened)
			return -1;
		if(timesOpened < otherTimesOpened)
			return 1;
		return 0;
	}

	public static int countGateOpening(int timesOpened)
	{
		return timesOpened + 1;
	}

	public static boolean rejectsSystemWideDial(boolean allowSystemWide, boolean systemWide)
	{
		return !allowSystemWide && systemWide;
	}

	public static boolean allowsEightChevronDial(boolean allowInterstellar, boolean eightChevron, boolean interstellar)
	{
		return allowInterstellar || !eightChevron || !interstellar;
	}
}
