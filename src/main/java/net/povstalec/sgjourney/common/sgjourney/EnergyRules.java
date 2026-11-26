package net.povstalec.sgjourney.common.sgjourney;

/** Energy arithmetic shared by the Java capability and the generated Rust module. */
public final class EnergyRules
{
	public static long generationTotal(long stored, long generated)
	{
		return stored + generated;
	}

	public static boolean generationFits(long total, long capacity)
	{
		return total <= capacity;
	}

	public static int regularEnergy(long energy)
	{
		return (int) Math.min((long) Integer.MAX_VALUE, energy);
	}

	public static long conduitShare(long offered, int outputs)
	{
		if(outputs <= 0) return 0L;
		return offered / (long) outputs;
	}

	public static long receivedEnergy(long stored, long capacity, long maxReceive, long requested)
	{
		return Math.min(capacity - stored, Math.min(maxReceive, requested));
	}

	public static long limitedExtraction(long maxExtract, long requested)
	{
		return Math.min(maxExtract, requested);
	}

	public static long depletedEnergy(long stored, long requested)
	{
		return Math.min(stored, requested);
	}

	public static long energyToTarget(long target, long stored, long maxExtract)
	{
		long needed = target - stored;
		if(needed < 0)
			return 0L;
		return Math.min(needed, maxExtract);
	}

	public static boolean powerCellNeedsFuel(long stored, long requested)
	{
		return stored < requested;
	}

	public static int powerCellFuelUnits(int available, long requested, long energyPerUnit)
	{
		return (int)Math.min((long)available, requested / energyPerUnit);
	}

	public static long fuelEnergy(int drained, long energyPerUnit)
	{
		return drained * energyPerUnit;
	}

	public static long powerCellBufferAfterConversion(long total, long extracted, long capacity)
	{
		return Math.min(capacity, total - extracted);
	}

	/** Returns the extracted energy, the energy left at the current level, and the entropy. */
	public static long[] depleteZeroPointEnergy(long energy, int entropy, long requested, long levelEnergy, int maxEntropy)
	{
		long extracted = 0L;
		while(requested >= energy && entropy < maxEntropy)
		{
			requested -= energy;
			extracted += energy;
			energy = levelEnergy;
			entropy++;
		}

		if(entropy >= maxEntropy)
			return new long[] {extracted, 0L, entropy};

		energy -= requested;
		extracted += requested;
		return new long[] {extracted, energy, entropy};
	}
}
