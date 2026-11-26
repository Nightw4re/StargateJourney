package net.povstalec.sgjourney.common.sgjourney;

/** Seeded axis selection shared by the Java structure placement and Horizon's structure worker. */
public final class UniqueStructurePlacementRules
{
    public static int axisChunk(long levelSeed, int axis, int salt, int offset, int min, int max)
    {
        if (max == 0)
            return offset;

        // Objects.hash(Long.valueOf(levelSeed), axis, salt), including Java int overflow.
        int hash = ((31 + (int) (levelSeed ^ (levelSeed >>> 32))) * 31 + axis) * 31 + salt;
        long mask = 281474976710655L;
        long multiplier = 25214903917L;
        long state = ((long) hash ^ multiplier) & mask;
        state = (state * multiplier + 11L) & mask;
        boolean negative = (state >>> 47) != 0;

        // java.util.Random.nextInt(origin, bound) consumes a 32-bit sample.
        int width = max - min + 1;
        state = (state * multiplier + 11L) & mask;
        int sample = (int) (state >>> 16);
        int value = sample & (width - 1);
        if ((width & (width - 1)) != 0)
        {
            int unsigned = sample >>> 1;
            value = unsigned % width;
            while (unsigned + (width - 1) - value < 0)
            {
                state = (state * multiplier + 11L) & mask;
                unsigned = ((int) (state >>> 16)) >>> 1;
                value = unsigned % width;
            }
        }
        return offset + (negative ? -max : min) + value;
    }
}
